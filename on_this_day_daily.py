#!/usr/bin/env python3
"""Build fact-checked, rights-screened America – On This Day documentaries."""
import json, os, re, subprocess, textwrap
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import requests
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import edge_tts
import asyncio

OUT=Path("on_this_day_output"); OUT.mkdir(exist_ok=True)
SESSION=requests.Session()
SESSION.headers.update({"User-Agent":"DigitalOrbitOnThisDay/1.0 (educational video; contact via GitHub repository)"})
TODAY=datetime.now(ZoneInfo("America/New_York"))
MONTH,DAY=TODAY.month,TODAY.day
MAX_VIDEOS=max(1,min(8,int(os.getenv("ON_THIS_DAY_MAX_VIDEOS","5"))))
W,H=1080,1920

def get_json(url, params=None):
    """Fetch Wikimedia JSON with bounded backoff for transient 429/5xx responses."""
    last_error=None
    for attempt,delay in enumerate((0,2,5,10)):
        if delay:
            import time
            time.sleep(delay)
        try:
            response=SESSION.get(url,params=params,timeout=30)
            if response.status_code==429 or 500<=response.status_code<600:
                last_error=requests.HTTPError(
                    f"Wikimedia temporary HTTP {response.status_code}",response=response)
                continue
            response.raise_for_status()
            return response.json()
        except requests.RequestException as exc:
            last_error=exc
            status=exc.response.status_code if getattr(exc,"response",None) is not None else None
            if status is not None and status not in (429,) and not 500<=status<600:
                raise
    raise RuntimeError(f"Wikimedia API unavailable after bounded retries: {last_error}")

def on_this_day():
    """Discover US-relevant anniversaries before making bounded Wikimedia summary calls."""
    import time

    url=f"https://api.wikimedia.org/feed/v1/wikipedia/en/onthisday/all/{MONTH:02d}/{DAY:02d}"
    data=get_json(url)
    us_terms=("united states","american","u.s.","usa"," president of the","congress",
              "washington, d.c.","new york city","california","massachusetts","virginia",
              "texas","white house","nasa","civil rights")
    candidates=[]
    for kind in ("events","births","deaths"):
        for item in data.get(kind,[]):
            year=item.get("year")
            pages=item.get("pages") or []
            if not year or not pages:
                continue
            page=pages[0]
            title=str(page.get("title") or "").strip()
            if not title:
                continue
            # The feed's own event text is a cheap discovery hint. It is not
            # treated as the final factual source; a page extract is still required.
            discovery=(title+" "+str(item.get("text") or "")).lower()
            if not any(term in discovery for term in us_terms):
                continue
            candidates.append((kind,int(year),title,page))

    max_lookups=max(10,min(40,int(os.getenv("ON_THIS_DAY_MAX_SUMMARY_LOOKUPS","30"))))
    candidates=candidates[:max_lookups]
    print("US-relevant On This Day candidates selected for bounded page verification:",
          len(candidates),"of",sum(len(data.get(k,[])) for k in ("events","births","deaths")),
          "| max lookups:",max_lookups)

    rows=[]
    for index,(kind,year,title,page) in enumerate(candidates):
        # Keep requests below Wikimedia's burst limits; transient 429/5xx
        # responses still receive the bounded retry policy in get_json().
        if index:
            time.sleep(0.35)
        try:
            summary=get_json("https://en.wikipedia.org/api/rest_v1/page/summary/"+
                             requests.utils.quote(title,safe=""))
        except Exception as exc:
            print("WIKIPEDIA SUMMARY SKIPPED:",title,type(exc).__name__,str(exc)[:180])
            continue
        extract=summary.get("extract","")
        if len(extract)<180:
            continue
        blob=(title+" "+extract).lower()
        if not any(term in blob for term in us_terms):
            continue
        rows.append({
            "kind":kind,"year":year,"title":title,"extract":extract,
            "url":page.get("content_urls",{}).get("desktop",{}).get("page") or
                  "https://en.wikipedia.org/wiki/"+requests.utils.quote(title.replace(" ","_"))
        })

    seen=set()
    clean_rows=[]
    for item in rows:
        key=(item["kind"],item["year"],item["title"].lower())
        if key not in seen:
            seen.add(key)
            clean_rows.append(item)
    clean_rows.sort(key=lambda item:(
        0 if item["kind"]=="events" else 1 if item["kind"]=="births" else 2,
        -len(item["extract"])
    ))
    print("Verified US On This Day history candidates:",len(clean_rows))
    return clean_rows

def make_script(item, api_key):
    from google import genai
    client=genai.Client(api_key=api_key)
    prompt=f"""Create an accurate, engaging 2–3 minute American history documentary narration for Digital Orbit's series AMERICA – ON THIS DAY.
Date: {MONTH:02d}/{DAY:02d}. Anniversary year: {item['year']}. Type: {item['kind']}.
Subject: {item['title']}
Reference extract: {item['extract'][:3500]}
Rules: use only facts supported by the supplied extract; do not invent quotations, motives, dates, locations, or details. Explain why the event/person matters in US history. If the extract is insufficient, return exactly SKIP. Do not claim this is the only event on this date. Write 260–360 words in natural US English. Start with a strong factual hook. Finish with a concise Digital Orbit sign-off. No headings, bullets, or production notes."""
    response=client.models.generate_content(model=os.getenv("ON_THIS_DAY_MODEL","gemini-3.5-flash-lite"),contents=prompt)
    text=(response.text or "").strip()
    if text=="SKIP" or len(text.split())<200: return None
    return text

def commons_image(query, dest):
    # Accept only Commons files with a clearly declared reusable licence.
    data=get_json("https://commons.wikimedia.org/w/api.php",{"action":"query","generator":"search","gsrsearch":"filetype:bitmap "+query,"gsrnamespace":6,"gsrlimit":8,"prop":"imageinfo","iiprop":"url|extmetadata","iiurlwidth":1400,"format":"json"})
    for page in (data.get("query",{}).get("pages",{}) or {}).values():
        info=(page.get("imageinfo") or [{}])[0]; meta=info.get("extmetadata",{})
        licence=re.sub("<[^>]+>","",meta.get("LicenseShortName",{}).get("value","")).strip()
        allowed=("cc0","cc by","cc-by","cc by-sa","cc-by-sa","public domain")
        if not any(a in licence.lower() for a in allowed): continue
        url=info.get("thumburl") or info.get("url")
        if not url: continue
        try:
            res=SESSION.get(url,timeout=45); res.raise_for_status()
            if len(res.content)<15000: continue
            dest.write_bytes(res.content)
            return {"file":page.get("title",""),"license":licence,"artist":re.sub("<[^>]+>","",meta.get("Artist",{}).get("value","")).strip(),"credit":re.sub("<[^>]+>","",meta.get("Credit",{}).get("value","")).strip(),"source":info.get("descriptionurl","")}
        except Exception: pass
    return None

def font(size,bold=False):
    paths=["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for p in paths:
        if Path(p).exists(): return ImageFont.truetype(p,size)
    return ImageFont.load_default()

def make_thumbnail(title,path):
    im=Image.new("RGB",(1280,720),(8,19,38)); d=ImageDraw.Draw(im)
    d.rectangle((0,0,1280,18),fill=(207,35,45)); d.text((70,80),"DIGITAL ORBIT  |  AMERICA – ON THIS DAY",font=font(27,True),fill=(180,205,230))
    words=textwrap.wrap(title,24)[:4]; y=220
    for line in words:
        d.text((70,y),line,font=font(58,True),fill="white",stroke_width=1,stroke_fill=(5,10,20)); y+=78
    d.text((70,625),f"{TODAY.strftime('%B')} {DAY}  •  AMERICAN HISTORY",font=font(25,True),fill=(238,190,85))
    im.save(path,quality=92)

def make_video(item, narration, index, image_path, credit):
    # Subject-based names make every MP4 identifiable in Actions artifacts and upload logs.
    slug=re.sub(r"[^a-z0-9]+","-",item["title"].lower()).strip("-")[:65].strip("-") or "american-history-story"
    base=OUT/f"{MONTH:02d}-{DAY:02d}-{item['year']}-{slug}"
    audio=Path(str(base)+".mp3"); still=Path(str(base)+".jpg"); video=Path(str(base)+".mp4"); thumb=Path(str(base)+"-thumb.jpg")
    # Documentary title card with licensed historical image and clear attribution in description.
    source=Image.open(image_path).convert("RGB")
    source.thumbnail((W,H))
    canvas=Image.new("RGB",(W,H),(5,12,24))
    ratio=max(W/source.width,H/source.height)
    bg=source.resize((int(source.width*ratio),int(source.height*ratio)))
    bg=bg.crop(((bg.width-W)//2,(bg.height-H)//2,(bg.width+W)//2,(bg.height+H)//2)).filter(ImageFilter.GaussianBlur(18))
    canvas.paste(bg)
    overlay=Image.new("RGBA",(W,H),(3,10,24,150)); canvas=Image.alpha_composite(canvas.convert("RGBA"),overlay).convert("RGB")
    d=ImageDraw.Draw(canvas); d.rectangle((0,0,W,18),fill=(190,35,45))
    d.text((65,105),"DIGITAL ORBIT  /  AMERICA – ON THIS DAY",font=font(28,True),fill=(225,230,238))
    title_lines=textwrap.wrap(item["title"],27)[:4]; y=500
    for line in title_lines:
        d.text((65,y),line,font=font(62,True),fill="white"); y+=82
    d.text((65,y+35),f"{MONTH:02d}/{DAY:02d}  •  {item['year']}",font=font(40,True),fill=(242,194,88))
    d.text((65,H-150),"A DIGITAL ORBIT HISTORY DOCUMENTARY",font=font(24,True),fill=(210,220,235))
    canvas.save(still,quality=93); make_thumbnail(item["title"],thumb)
    async def tts(): await edge_tts.Communicate(narration,"en-US-GuyNeural",rate="-3%").save(str(audio))
    asyncio.run(tts())
    subprocess.run(["ffmpeg","-y","-loop","1","-i",str(still),"-i",str(audio),"-c:v","libx264","-tune","stillimage","-vf",f"scale={W}:{H},format=yuv420p","-c:a","aac","-b:a","192k","-shortest","-movflags","+faststart",str(video)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if video.stat().st_size<1_000_000: raise RuntimeError("Rendered video is unexpectedly small")
    desc=(f"On {TODAY.strftime('%B')} {DAY}, {item['year']}: {item['title']}.\\n\\n"
          f"An American history documentary from Digital Orbit.\\n\\n"
          f"Historical reference: {item['url']}\\n"
          f"Image: {credit.get('file','')}; licence: {credit.get('license','')}; "
          f"creator: {credit.get('artist','')}; source: {credit.get('source','')}\\n\\n"
          "#AmericaOnThisDay #AmericanHistory #DigitalOrbit")
    return {"title":f"America on This Day: {item['title']} ({item['year']})","description":desc,"video":str(video),"thumbnail":str(thumb),"source":item["url"]}

def main():
    keys=[os.getenv("GOOGLE_API_KEY_1",""),os.getenv("GOOGLE_API_KEY_2",""),os.getenv("GOOGLE_API_KEY_3",""),os.getenv("GOOGLE_API_KEY","")]
    key=next((x for x in keys if x.strip()),"")
    if not key: raise RuntimeError("No Gemini API key configured (GOOGLE_API_KEY_1/2/3 or GOOGLE_API_KEY).")
    candidates=on_this_day()
    report={"date":TODAY.strftime("%Y-%m-%d"),"candidates":len(candidates),"created":[],"skipped":[]}
    for item in candidates:
        if len(report["created"])>=MAX_VIDEOS: break
        try:
            image=OUT/"commons_candidate.jpg"
            credit=commons_image(item["title"],image)
            if not credit:
                report["skipped"].append({"title":item["title"],"reason":"No Commons image with accepted reusable licence found"}); continue
            narration=make_script(item,key)
            if not narration:
                report["skipped"].append({"title":item["title"],"reason":"Narration fact/quality gate returned SKIP"}); continue
            result=make_video(item,narration,len(report["created"]),image,credit)
            report["created"].append(result)
            print("VIDEO READY:",result["title"])
        except Exception as exc:
            report["skipped"].append({"title":item["title"],"reason":str(exc)[:350]})
            print("CANDIDATE SKIPPED:",item["title"],str(exc)[:250])
    (OUT/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("ON THIS DAY REPORT:",json.dumps(report,indent=2))
    if os.getenv("ON_THIS_DAY_UPLOAD_ENABLED","false").lower()=="true" and report["created"]:
        from youtube_upload import upload_long_video
        for i,item in enumerate(report["created"]):
            upload_long_video(item["video"],item["title"],item["description"],item["source"],category_id="27",publish_offset_minutes=20*i,thumbnail_path=item["thumbnail"],seo_tags=["America On This Day","American history","US history","Digital Orbit","history documentary"])
            if os.getenv("INSTAGRAM_AUTO_PUBLISH", "false").strip().lower() in ("1", "true", "yes", "on"):
                try:
                    from instagram_reels import publish_instagram_reel
                    instagram_caption = (
                        f"{item['title']}\\n\\n{item['description'][:900]}\\n\\n"
                        "#AmericaOnThisDay #AmericanHistory #DigitalOrbit #HistoryReels"
                    )
                    instagram_result = publish_instagram_reel(
                        item["video"], instagram_caption, is_ai_generated=False
                    )
                    print("INSTAGRAM AMERICA ON THIS DAY RESULT:", instagram_result)
                except Exception as instagram_error:
                    print("INSTAGRAM AMERICA ON THIS DAY DEFERRED:", type(instagram_error).__name__, str(instagram_error)[:500])
if __name__=="__main__": main()

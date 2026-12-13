import os, re, json, time, asyncio, subprocess
from pathlib import Path
from datetime import datetime, timedelta, timezone
import requests, edge_tts

OUT=Path("longform_output"); OUT.mkdir(exist_ok=True)
NASA="https://images-api.nasa.gov"; DVIDS="https://api.dvidshub.net"
UA="DigitalOrbitLongform/1.0"
MAX_MB=int(os.getenv("LONGFORM_MAX_DOWNLOAD_MB","400"))
MIN_SEC=int(os.getenv("LONGFORM_MIN_SECONDS","360"))
MAX_SEC=int(os.getenv("LONGFORM_MAX_SECONDS","600"))

def log(*x): print("[LONGFORM]",*x,flush=True)
def clean(x): return re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",str(x or ""))).strip()
def gemini(prompt):
    try:
        from google import genai
        from google.genai import types
    except Exception: return ""
    for name in ("GOOGLE_API_KEY_1","GOOGLE_API_KEY_2","GOOGLE_API_KEY_3","GOOGLE_API_KEY"):
        key=os.getenv(name,"").strip()
        if not key: continue
        try:
            c=genai.Client(api_key=key,http_options=types.HttpOptions(timeout=180000))
            t=(c.models.generate_content(model=os.getenv("LONGFORM_GEMINI_MODEL",os.getenv("GEMINI_MODEL","gemini-3.8-flash")),contents=prompt).text or "").strip()
            if len(t.split())>650 and "SKIP_STORY" not in t: return t
        except Exception as e: log("Gemini:",type(e).__name__,str(e)[:160])
    return ""
def get_nasa():
    out=[]; seen=set()
    for q in ["NASA Artemis mission rocket spacecraft","NASA space telescope discovery","NASA International Space Station science"]:
        try:
            j=requests.get(NASA+"/search",params={"q":q,"media_type":"video","page_size":20},timeout=25).json()
            for it in j.get("collection",{}).get("items",[]):
                d=(it.get("data") or [{}])[0]; nid=d.get("nasa_id")
                if not nid or nid in seen or not it.get("href"): continue
                seen.add(nid); out.append({"source":"NASA","id":nid,"title":clean(d.get("title")),"description":clean(d.get("description"))[:4000],"manifest":it["href"],"url":"https://images.nasa.gov/details/"+nid,"date":d.get("date_created",""),"center":clean(d.get("center")),"creator":clean(d.get("secondary_creator")),"photographer":clean(d.get("photographer")),"rights_note":clean(d.get("copyright"))})
        except Exception as e: log("NASA search:",type(e).__name__,str(e)[:140])
    return out
def get_dvids():
    key=os.getenv("DVIDS_API_KEY","").strip()
    if not key: log("DVIDS_API_KEY missing"); return []
    out=[]; seen=set()
    for q in ["US Space Force satellite space technology","US military aircraft training operations"]:
        try:
            j=requests.get(DVIDS+"/search",params={"api_key":key,"q":q,"type":"video","max_results":30,"sort":"publishdate","sortdir":"desc","short_description_length":300},timeout=25).json()
            for x in j.get("results",[]):
                aid=str(x.get("id",""))
                if not aid.startswith("video:") or aid in seen: continue
                seen.add(aid); out.append({"source":"DVIDS","id":aid,"title":clean(x.get("title")),"description":clean(x.get("short_description"))[:4000],"url":x.get("url",""),"date":x.get("date_published",""),"credit":x.get("credit","")})
        except Exception as e: log("DVIDS search:",type(e).__name__,str(e)[:140])
    return out
def video_url(item):
    if item["source"]=="NASA":
        j=requests.get(item["manifest"],timeout=30).json()
        urls=[u for u in j if isinstance(u,str) and u.lower().split("?")[0].endswith(".mp4")]
        urls.sort(key=lambda u:(0 if re.search(r"~(720|1080)p",u,re.I) else 1,len(u)))
        return urls[0] if urls else ""
    key=os.getenv("DVIDS_API_KEY","")
    j=requests.get(DVIDS+"/asset",params={"api_key":key,"id":item["id"]},timeout=30).json()
    details=j.get("results") or {}; item["credit"]=details.get("credit") or item.get("credit") or "DVIDS"
    item["rights_note"]=clean(details.get("copyright") or details.get("rights") or details.get("usage") or "")
    files=details.get("files") or []; opts=[]
    for f in files:
        if isinstance(f,dict):
            u=f.get("src") or f.get("url") or ""
            if u.startswith("https://") and ".mp4" in u.lower() and int(f.get("size") or 0)<=MAX_MB*1024*1024: opts.append((int(f.get("height") or 0),u))
    opts.sort(reverse=True); return opts[0][1] if opts else ""
def rights_check(item):
    # Reject assets whose available metadata explicitly signals restricted rights.
    fields=[item.get("rights_note",""),item.get("description",""),item.get("title","")]
    if item.get("source")=="NASA":
        fields += [item.get("creator",""),item.get("photographer","")]
    metadata=" ".join(fields).lower()
    restricted=("©","copyrighted","all rights reserved","used with permission",
                "permission required","not for commercial use","no commercial use",
                "third-party copyright","third party copyright","rights holder")
    hit=next((term for term in restricted if term in metadata),None)
    if hit:
        log(item.get("source"),"rights gate: explicit restriction detected; skipped",hit)
        return False
    if item.get("source")=="DVIDS" and not item.get("credit"):
        log("DVIDS","rights gate: missing attribution; skipped")
        return False
    return True

def fetch_clip(item,path):
    u=video_url(item)
    if not u or not rights_check(item): return False
    r=requests.get(u,stream=True,timeout=(15,90)); r.raise_for_status(); n=0
    with path.open("wb") as f:
        for b in r.iter_content(512*1024):
            if not b: continue
            n+=len(b)
            if n>MAX_MB*1024*1024: path.unlink(missing_ok=True); return False
            f.write(b)
    return n>200000
def duration(path):
    p=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,timeout=30)
    return float(p.stdout.strip()) if p.returncode==0 and p.stdout.strip() else 0
def voice(text,path): asyncio.run(edge_tts.Communicate(text,"en-US-AndrewNeural").save(str(path)))
def render(source,item,clips,narration):
    slug=re.sub(r"[^a-z0-9]+","_",item["title"].lower())[:50].strip("_")
    audio=OUT/f"{source}_{slug}.mp3"; final=OUT/f"{source}_{slug}.mp4"; voice(narration,audio)
    sec=duration(audio)
    if not MIN_SEC<=sec<=MAX_SEC: raise ValueError(f"voice duration {sec:.1f}s outside target")
    words=narration.split(); groups=[" ".join(words[i:i+10]) for i in range(0,len(words),10)]
    def ts(value):
        ms=int(value*1000); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); s,ms=divmod(ms,1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
    srt=OUT/f"{source}_{slug}.srt"; rows=[]; cursor=0; total=max(1,len(words))
    for n,group in enumerate(groups,1):
        start=sec*cursor/total; cursor+=len(group.split()); end=sec*cursor/total
        rows.extend([str(n),f"{ts(start)} --> {ts(end)}",group,""])
    srt.write_text("\n".join(rows),encoding="utf-8")
    parts=[]
    for i,clip in enumerate(clips):
        part=OUT/f"{source}_{slug}_part{i}.mp4"; span=sec/len(clips)
        subprocess.run(["ffmpeg","-y","-stream_loop","-1","-i",str(clip),"-t",str(span),"-vf","scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=25","-an","-c:v","libx264","-preset","veryfast","-crf","24",str(part)],check=True,capture_output=True,timeout=600); parts.append(part)
    concat=OUT/f"{source}_{slug}_concat.txt"; concat.write_text("\n".join("file '"+p.resolve().as_posix()+"'" for p in parts)+"\n")
    subprocess.run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat),"-i",str(audio),"-vf",f"subtitles='{srt.resolve().as_posix()}':force_style='FontName=DejaVu Sans,FontSize=22,Outline=2,Shadow=1,Alignment=2,MarginV=38'","-map","0:v","-map","1:a","-t",str(sec),"-c:v","libx264","-preset","veryfast","-crf","22","-c:a","aac","-b:a","160k","-pix_fmt","yuv420p","-movflags","+faststart",str(final)],check=True,capture_output=True,timeout=900)
    return final
def make_thumbnail(clip_path,item,output_path):
    """Create a high-contrast 1280x720 YouTube thumbnail from approved source footage."""
    from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
    frame=OUT/(output_path.stem+"_thumb_frame.jpg")
    subprocess.run(["ffmpeg","-y","-ss","3","-i",str(clip_path),"-frames:v","1","-q:v","2",str(frame)],
                   check=True,capture_output=True,timeout=90)
    if not frame.exists() or frame.stat().st_size<1000:
        raise RuntimeError("Could not extract a thumbnail frame.")
    image=Image.open(frame).convert("RGB")
    w,h=image.size
    scale=max(1280/w,720/h)
    image=image.resize((int(w*scale),int(h*scale)),Image.Resampling.LANCZOS)
    left=(image.width-1280)//2; top=(image.height-720)//2
    image=image.crop((left,top,left+1280,top+720))
    image=ImageEnhance.Color(image).enhance(1.18)
    image=ImageEnhance.Contrast(image).enhance(1.12).convert("RGBA")
    # Darken the left half so short, readable headline text stands out.
    overlay=Image.new("RGBA",(1280,720),(0,0,0,0)); pix=overlay.load()
    for x in range(1280):
        alpha=int(205*max(0,1-x/980)**1.25)
        for y in range(720): pix[x,y]=(4,10,22,alpha)
    image=Image.alpha_composite(image,overlay)
    draw=ImageDraw.Draw(image)
    fonts=["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"]
    font_path=next((p for p in fonts if Path(p).exists()),None)
    if not font_path: raise RuntimeError("Thumbnail font unavailable.")
    label_font=ImageFont.truetype(font_path,28)
    title_font=ImageFont.truetype(font_path,66)
    small_font=ImageFont.truetype(font_path,24)
    source=item.get("source","SPACE").upper()
    accent=(40,190,255,255) if source=="NASA" else (255,178,55,255)
    draw.rounded_rectangle((64,54,300,106),radius=12,fill=accent)
    draw.text((82,64),source+" • EXPLAINED",font=label_font,fill=(5,13,25,255))
    # Build a concise 3-5 word headline using only words in the factual source title.
    import re
    words=re.findall(r"[A-Za-z0-9]+",item.get("title",""))
    stop={"the","and","for","with","from","into","over","after","before","update","video","official"}
    selected=[x for x in words if x.lower() not in stop][:5]
    headline=" ".join(selected).upper() or source+" UPDATE"
    max_width=650
    lines=[]; line=""
    for word in headline.split():
        test=(line+" "+word).strip()
        if draw.textbbox((0,0),test,font=title_font)[2] <= max_width: line=test
        else:
            if line: lines.append(line)
            line=word
    if line: lines.append(line)
    if len(lines)>3: lines=lines[:3]
    y=190
    for line in lines:
        draw.text((68,y+4),line,font=title_font,fill=(0,0,0,190),stroke_width=2,stroke_fill=(0,0,0,180))
        draw.text((64,y),line,font=title_font,fill=(255,255,255,255),stroke_width=1,stroke_fill=(0,0,0,100))
        y+=84
    draw.rounded_rectangle((66,620,440,670),radius=10,fill=(5,14,29,225),outline=accent,width=2)
    draw.text((88,631),"DIGITAL ORBIT  |  FULL STORY",font=small_font,fill=(255,255,255,255))
    image.convert("RGB").save(output_path,"JPEG",quality=93,optimize=True)
    frame.unlink(missing_ok=True)
    log("Thumbnail created",output_path)
    return output_path

def terms(value):
    stop={"the","and","for","with","from","this","that","into","over","after","before","your","you","are","was","were","has","have","news","video","official"}
    return {w for w in re.findall(r"[a-z0-9]{3,}",(value or "").lower()) if w not in stop}
def create(source,items,offset):
    candidates=[x for x in items if x["source"]==source and len(x["description"].split())>25]
    candidates.sort(key=lambda x:x.get("date",""),reverse=True)
    if not candidates: log(source,"no factual source item"); return None
    item=candidates[0]
    topic=terms(item["title"]+" "+item["description"][:700])
    relevant=[]
    for candidate in candidates:
        words=terms(candidate["title"]+" "+candidate["description"][:500])
        overlap=len(topic & words)/max(1,len(topic))
        if candidate["id"]==item["id"] or overlap>=0.22:
            relevant.append(candidate)
    candidates=relevant[:8]
    if len(candidates)<1: log(source,"no topic-matched footage"); return None
    prompt=f"""Write an original 6-10 minute English YouTube documentary narration (1000-1150 words) for Digital Orbit using ONLY the official source details below. Explain context, confirmed facts, what footage depicts, why it matters, limitations and conclusion. No invented facts, quotes, dates, numbers or mission status. Identify archival footage accurately. No filler. Brief subscribe invitation near end. Return narration only or SKIP_STORY. TITLE: {item['title']} SOURCE: {item.get('url','')} DETAILS: {item['description'][:3500]}"""
    narration=gemini(prompt)
    if not narration: log(source,"no sufficiently long Gemini script; safely skipped"); return None
    clips=[]; used=[]
    for n,c in enumerate(candidates[:8]):
        try:
            p=OUT/f"{source.lower()}_clip_{offset}_{len(clips)}.mp4"
            if fetch_clip(c,p) and duration(p)>8: clips.append(p); used.append(c)
            if len(clips)>=4: break
        except Exception as e: log(source,"clip rejected",type(e).__name__,str(e)[:120])
    if not clips: log(source,"no usable video assets"); return None
    video=render(source,item,clips,narration)
    thumbnail=make_thumbnail(clips[0],item,video.with_suffix(".jpg"))
    sources=[{"title":x["title"],"url":x.get("url",""),"credit":x.get("credit","")} for x in used]
    desc=item["title"]+"\n\nDigital Orbit original explainer based on official "+source+" source material.\n\nFootage sources:\n"+"\n".join(f"- {x['title']} | {x['url']} | {x['credit']}" for x in sources)
    (video.with_suffix(".json")).write_text(json.dumps({"source":source,"title":item["title"],"description":desc,"assets":sources},indent=2))
    if os.getenv("LONGFORM_UPLOAD_ENABLED","false").lower()=="true":
        from youtube_upload import upload_long_video
        log("Upload result",upload_long_video(video,item["title"],desc,item.get("url",""),"28" if source=="NASA" else "25",offset,thumbnail))
    log(source,"rendered",video); return str(video)
def main():
    for x in ("ffmpeg","ffprobe"): subprocess.run([x,"-version"],check=True,capture_output=True)
    nasa=get_nasa(); dvids=get_dvids(); results=[]
    for i,(s,items) in enumerate((("NASA",nasa),("DVIDS",dvids))):
        try:
            x=create(s,items,i*15)
            if x: results.append(x)
        except Exception as e: log(s,"pipeline safely failed",type(e).__name__,str(e)[:220])
    (OUT/"daily_report.json").write_text(json.dumps({"date_utc":datetime.now(timezone.utc).isoformat(),"videos":results,"target":"1 NASA + 1 DVIDS long-form video"},indent=2))
    log("Finished:",len(results),"of 2 target videos.")
if __name__=="__main__": main()

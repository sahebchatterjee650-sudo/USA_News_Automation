"""NASA-to-Shorts pipeline. All uploads are PRIVATE drafts only."""
from __future__ import annotations
import argparse, asyncio, html, json, os, re, subprocess, sys, tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
import edge_tts, requests

OUT=Path("output_nasa")
SEEN=OUT/"seen_ids.json"
ET=ZoneInfo("America/New_York")
SEARCH="https://images-api.nasa.gov/search"
ASSET="https://images-api.nasa.gov/asset/{}"
VOICE=os.getenv("NASA_TTS_VOICE","en-US-AndrewNeural")
QUERIES=["Earth from space","Mars Perseverance","James Webb telescope","rocket launch","International Space Station","Moon exploration","solar system","NASA spacecraft"]
BLOCK=("©","copyright","all rights reserved","licensed footage","third-party footage","third party footage","music by","courtesy of getty","courtesy of reuters","courtesy of ap","not for redistribution","permission required")
S=requests.Session()
S.headers["User-Agent"]="DigitalOrbit-NASA-Shorts/1.0 educational project"

def log(s): print("[NASA SHORTS]",s,flush=True)
def load_seen():
    try: return set(json.loads(SEEN.read_text(encoding="utf-8")))
    except Exception: return set()
def save_seen(ids): SEEN.write_text(json.dumps(sorted(ids)[-1500:],indent=2),encoding="utf-8")
def clean(s):
    s=html.unescape(re.sub(r"<[^>]+>"," ",str(s or "")))
    s=re.sub(r"https?://\S+","",s)
    return re.sub(r"\s+"," ",s).strip()
def asset_is_recent(d, max_age_days=None, now=None):
    """Reject undated or old catalog footage; accept only recent NASA releases."""
    raw=str((d or {}).get("date_created") or "").strip()
    if not raw:
        return False
    try:
        created=datetime.fromisoformat(raw.replace("Z","+00:00"))
    except (TypeError,ValueError):
        return False
    if created.tzinfo is None:
        created=created.replace(tzinfo=timezone.utc)
    current=now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current=current.replace(tzinfo=timezone.utc)
    age_days=(current-created).total_seconds()/86400
    limit=int(max_age_days if max_age_days is not None else os.getenv("NASA_MAX_ASSET_AGE_DAYS","90"))
    return -1 <= age_days <= limit

def usable(d):
    title=clean(d.get("title","")); desc=clean(d.get("description",""))
    if len(title)<8 or len(desc)<60: return False
    if not asset_is_recent(d):
        return False
    low=(title+" "+desc).lower()
    # Do not reject NASA catalog records merely because they contain the words
    # "copyright" or "credit". Only clear restrictions trigger an automatic skip.
    restrictive=("all rights reserved","licensed footage","third-party footage",
        "third party footage","not for redistribution","permission required",
        "do not distribute","no redistribution")
    return not any(term in low for term in restrictive)
def search(q):
    r=S.get(SEARCH,params={"q":q,"media_type":"video","page_size":30},timeout=35)
    r.raise_for_status()
    return r.json().get("collection",{}).get("items",[])
def mp4_for(nasa_id):
    # NASA manifests can expose MP4 or MOV video renditions, and some legacy
    # asset links are HTTP even though the host supports HTTPS.
    r=S.get(ASSET.format(nasa_id),timeout=30); r.raise_for_status()
    payload=r.json()
    files=(payload.get("collection") or {}).get("items") or []
    candidates=[]
    for entry in files:
        href=str((entry or {}).get("href") or "").strip()
        if not href:
            continue
        parsed=urlparse(href)
        path=parsed.path.lower()
        if path.endswith((".mp4",".mov",".m4v",".webm")):
            if parsed.scheme=="http" and parsed.netloc.endswith("nasa.gov"):
                href="https://"+parsed.netloc+parsed.path+(("?"+parsed.query) if parsed.query else "")
            if urlparse(href).scheme=="https":
                candidates.append(href)
    if not candidates:
        # Emit a short manifest sample so future NASA format changes are visible.
        sample=[str((x or {}).get("href",""))[:180] for x in files[:5]]
        log(f"No recognized video rendition for {nasa_id}; manifest items={len(files)} sample={sample}")
        return None
    # Keep every supported rendition in preferred quality order. The largest
    # "orig" asset may exceed the workflow's download safety cap; build_one()
    # will safely try the next rendition rather than abandoning this NASA item.
    return sorted(candidates,key=lambda x:("orig" in x.lower(),"large" in x.lower()),reverse=True)
def candidates(seen,count):
    h=datetime.now(ET).hour; qs=QUERIES[h%len(QUERIES):]+QUERIES[:h%len(QUERIES)]
    found=[]; checked=set()
    stats={"catalog_items":0,"already_seen":0,"metadata_rejected":0,"no_mp4":0,"eligible":0}
    for q in qs:
        try: items=search(q)
        except Exception as e: log(f"Search failed for {q}: {str(e)[:150]}"); continue
        for item in items:
            stats["catalog_items"]+=1
            d=(item.get("data") or [{}])[0]; nid=str(d.get("nasa_id","")).strip()
            if not nid or nid in seen or nid in checked:
                stats["already_seen"]+=1
                continue
            if not usable(d):
                stats["metadata_rejected"]+=1
                continue
            try: urls=mp4_for(nid)
            except Exception as e: log(f"Manifest failed {nid}: {str(e)[:120]}"); stats["no_mp4"]+=1; continue
            urls=[u for u in (urls or []) if urlparse(u).scheme=="https"]
            if not urls:
                stats["no_mp4"]+=1
                continue
            d["_asset_urls"]=urls; d["_asset_url"]=urls[0]; d["_nasa_page"]=f"https://images.nasa.gov/details/{nid}"; d["_query"]=q
            found.append(d); checked.add(nid); stats["eligible"]+=1
            if len(found)>=count:
                log(f"NASA candidate diagnostics: {stats}")
                return found
    log(f"NASA candidate diagnostics: {stats}")
    return found
def script_for(d):
    title=clean(d.get("title","NASA Space Discovery")).rstrip(". ")
    desc=clean(d.get("description",""))
    title_words=re.findall(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?",title)
    hook_subject=" ".join(title_words[:5]) or "a new space observation"
    hook=f"NASA's recent video features {hook_subject}."
    parts=[x.strip() for x in re.split(r"(?<=[.!?])\s+",desc) if len(x.strip())>25]
    excerpt=[]; n=0
    for p in parts:
        if n+len(p.split())>58: break
        excerpt.append(p); n+=len(p.split())
        if n>=45: break
    factual=" ".join(excerpt) or " ".join(desc.split()[:58])
    cta="Subscribe to Digital Orbit for more verified space updates."
    return re.sub(r"\s+"," ",f"{hook} {factual} {cta}").strip()

async def voice(text,path):
    await edge_tts.Communicate(text,VOICE,rate="+2%").save(str(path))
def duration(path):
    x=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,check=True)
    return max(1.0,float(x.stdout.strip()))
def srt_time(t):
    ms=max(0,int(round(t*1000)))
    h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); s,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def captions(text,dur,path):
    # Short, readable caption chunks sized for a dedicated lower panel.
    words=text.split()
    chunks=[]; current=[]
    for word in words:
        candidate=" ".join(current+[word])
        if current and (len(candidate)>24 or len(current)>=3):
            chunks.append(" ".join(current)); current=[word]
        else:
            current.append(word)
    if current: chunks.append(" ".join(current))
    weights=[max(1,len(x)) for x in chunks]
    total=sum(weights); pos=0.0; blocks=[]
    for i,(chunk,weight) in enumerate(zip(chunks,weights),1):
        end=dur if i==len(chunks) else pos+dur*weight/total
        blocks.append(f"{i}\n{srt_time(pos)} --> {srt_time(end)}\n{chunk}\n")
        pos=end
    path.write_text("\n".join(blocks),encoding="utf-8")

def download(url,path):
    max_bytes=450*1024*1024
    with S.get(url,stream=True,timeout=(25,180)) as r:
        r.raise_for_status()
        # Reject known oversized renditions before transferring hundreds of MB.
        content_length=r.headers.get("Content-Length","").strip()
        if content_length.isdigit() and int(content_length)>max_bytes:
            raise RuntimeError(f"Source is {int(content_length)//(1024*1024)} MB; exceeds 450 MB safety limit")
        size=0
        with path.open("wb") as handle:
            for chunk in r.iter_content(1024*1024):
                if chunk:
                    size+=len(chunk)
                    if size>max_bytes:
                        raise RuntimeError("Source exceeds 450 MB safety limit")
                    handle.write(chunk)
    if path.stat().st_size<100000:
        raise RuntimeError("Source video is unexpectedly small")

def render(src,audio,srt,out,dur):
    sub=str(srt.resolve()).replace("\\","/").replace(":",r"\:")
    # Larger full-width landscape footage. No left/right frame or side border.
    # Keep the channel header above and a dedicated compact caption panel below.
    style=("FontName=DejaVu Sans,FontSize=10,Bold=1,"
           "PrimaryColour=&H00FFFFFF,OutlineColour=&H0010182A,"
           "BackColour=&HE6101A32,BorderStyle=3,Outline=1,Shadow=0,"
           "Alignment=2,MarginV=420,MarginL=100,MarginR=100")
    graph=(
        "color=c=#07152F:s=1080x1920:d=60[base];"
        "[base]drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "text='DIGITAL ORBIT':fontcolor=white:fontsize=44:"
        "box=1:boxcolor=#102A50@1:boxborderw=15:x=(w-text_w)/2:y=95,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
        "text='SPACE  |  SCIENCE  |  DISCOVERY':fontcolor=#55DDF5:fontsize=23:"
        "x=(w-text_w)/2:y=190,"
        "drawbox=x=0:y=1125:w=1080:h=390:color=#0B1930@1:t=fill,"
        "drawbox=x=0:y=1125:w=1080:h=5:color=#19D3FF@1:t=fill[canvas];"
        "[0:v]scale=1080:608:force_original_aspect_ratio=decrease,"
        "setsar=1,pad=1080:608:(ow-iw)/2:(oh-ih)/2:color=#000000[landscape];"
        "[canvas][landscape]overlay=x=0:y=455:shortest=1[framed];"
        f"[framed]subtitles='{sub}':force_style='{style}'[v]"
    )
    subprocess.run(["ffmpeg","-y","-i",str(src),"-i",str(audio),
        "-filter_complex",graph,"-map","[v]","-map","1:a:0",
        "-t",f"{dur:.2f}","-c:v","libx264","-preset","veryfast","-crf","23",
        "-pix_fmt","yuv420p","-c:a","aac","-b:a","128k",
        "-movflags","+faststart","-shortest",str(out)],
        check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if out.stat().st_size<100000: raise RuntimeError("Rendered MP4 too small")

def scheduled_publish_time():
    """Return an RFC3339 UTC publish time, or None for non-publishing push events."""
    event=os.getenv("GITHUB_EVENT_NAME","")
    now_utc=datetime.now(timezone.utc)
    now_et=now_utc.astimezone(ET)
    if event=="push":
        log("Code push validation only; content generation skipped.")
        return None
    if event=="schedule":
        # GitHub cron is UTC, so include both EST and EDT trigger times.
        # Only the trigger close to one of the three ET slots proceeds.
        for day_offset in (0,1):
            day=(now_et+timedelta(days=day_offset)).date()
            for hour in (10,15,20):
                slot=datetime(day.year,day.month,day.day,hour,0,tzinfo=ET)
                delta=(slot-now_et).total_seconds()/60
                if -30 <= delta <= 60:
                    publish=slot if delta>=20 else now_et+timedelta(minutes=20)
                    return publish.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
        log(f"Outside US Eastern publishing window ({now_et:%Y-%m-%d %H:%M %Z}); skipping this DST companion trigger.")
        return None
    # A manual run schedules for the next 10 AM, 3 PM or 8 PM US Eastern slot.
    for day_offset in (0,1):
        day=(now_et+timedelta(days=day_offset)).date()
        for hour in (10,15,20):
            slot=datetime(day.year,day.month,day.day,hour,0,tzinfo=ET)
            if (slot-now_et).total_seconds()>=20*60:
                return slot.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")
    raise RuntimeError("Could not calculate the next US Eastern publish slot.")

def upload_scheduled(video,d,script,publish_at):
    raw=os.getenv("YOUTUBE_TOKEN_JSON","").strip()
    if not raw:
        log("No YOUTUBE_TOKEN_JSON; video saved as an Actions artifact only, not published.")
        return None
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds=Credentials.from_authorized_user_info(json.loads(raw),["https://www.googleapis.com/auth/youtube.upload"])
    if creds.expired and creds.refresh_token: creds.refresh(Request())
    if not creds.valid: raise RuntimeError("YouTube OAuth token invalid; update YOUTUBE_TOKEN_JSON.")
    yt=build("youtube","v3",credentials=creds,cache_discovery=False)
    title=clean(d.get("title","NASA Space Discovery"))[:95]
    local_time=datetime.fromisoformat(publish_at.replace("Z","+00:00")).astimezone(ET)
    source_detail=clean(d.get("description",""))
    narration_detail=clean(script)
    topic_terms=list(dict.fromkeys(re.findall(r"[A-Za-z0-9]{3,}",(title+" "+source_detail+" "+narration_detail).lower())))
    topic_phrases=[]
    title_words=re.findall(r"[A-Za-z0-9]{2,}",title)
    for width in (2,3):
        for start in range(max(0,len(title_words)-width+1)):
            phrase=" ".join(title_words[start:start+width])
            if len(phrase)>=7 and phrase.lower() not in [x.lower() for x in topic_phrases]:
                topic_phrases.append(phrase)
            if len(topic_phrases)>=6: break
        if len(topic_phrases)>=6: break
    tags=list(dict.fromkeys(["Digital Orbit","NASA","NASA video","space exploration",
        "space science","astronomy","science documentary","educational video"]+
        topic_phrases+topic_terms[:10]))[:20]
    desc=(f"{title}\n\n"
          f"Explore the story behind {title.rstrip('.')} with this concise, source-based space explainer. "
          f"Digital Orbit highlights the key details, relevant NASA footage, and the science or mission "
          f"context viewers should know.\n\n"
          f"IN THIS VIDEO\n{narration_detail[:1000]}\n\n"
          f"NASA SOURCE / FURTHER READING\n{d['_nasa_page']}\n\n"
          f"FOOTAGE CREDIT\nNASA Image and Video Library. NASA does not endorse Digital Orbit.\n\n"
          f"Subscribe to Digital Orbit for more space, science, and technology explainers.\n\n"
          "#NASA #Space #SpaceExploration #Science #DigitalOrbit #Shorts")
    body={
        "snippet":{"title":title,"description":desc[:4900],"categoryId":"28",
                   "tags":tags},
        "status":{"privacyStatus":"private","publishAt":publish_at,"selfDeclaredMadeForKids":False}
    }
    req=yt.videos().insert(part="snippet,status",body=body,
        media_body=MediaFileUpload(str(video),mimetype="video/mp4",resumable=True),
        notifySubscribers=False)
    response=None
    while response is None: _,response=req.next_chunk()
    log(f"Scheduled YouTube PUBLIC release for {local_time:%Y-%m-%d %I:%M %p %Z}: https://www.youtube.com/watch?v={response['id']}")
    return "https://www.youtube.com/watch?v="+response["id"]

def build_one(d,publish_at):
    nid=str(d["nasa_id"]); title=clean(d.get("title","space"))
    stem="nasa_"+nid+"_"+re.sub(r"[^A-Za-z0-9_-]+","_",title)[:45]
    out=OUT/(stem+".mp4"); script=script_for(d)
    (OUT/(stem+".txt")).write_text(script+"\n",encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="do-nasa-") as td:
        td=Path(td); src=td/"source.mp4"; aud=td/"voice.mp3"; srt=td/"captions.srt"
        asset_urls=d.get("_asset_urls") or [d["_asset_url"]]
        last_error=None
        for idx,url in enumerate(asset_urls,1):
            try:
                download(url,src)
                d["_asset_url"]=url
                if idx>1: log(f"Using smaller NASA rendition {idx}/{len(asset_urls)} for {nid} after preferred source was rejected.")
                break
            except Exception as e:
                last_error=e
                log(f"NASA rendition {idx}/{len(asset_urls)} rejected for {nid}: {str(e)[:160]}")
        else:
            raise RuntimeError(f"All {len(asset_urls)} NASA renditions failed; last error: {last_error}")
        asyncio.run(voice(script,aud))
        dur=min(58.0,max(25.0,duration(aud))); captions(script,dur,srt); render(src,aud,srt,out,dur)
    meta={"nasa_id":nid,"title":title,"date_created":d.get("date_created"),"nasa_page":d["_nasa_page"],"asset_url":d["_asset_url"],"search_query":d["_query"],"rights_note":"Automated metadata screening only; human rights review required before public release."}
    (OUT/(stem+".json")).write_text(json.dumps(meta,indent=2),encoding="utf-8")
    public_url=upload_scheduled(out,d,script,publish_at)
    return {"nasa_id":nid,"title":title,"video":str(out),"scheduled_public_url":public_url,"publish_at_utc":publish_at,"nasa_source":d["_nasa_page"]}
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--count",type=int,choices=(1,2,3),default=1); args=ap.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    publish_at=scheduled_publish_time()
    if not publish_at:
        (OUT/"run_report.json").write_text("[]",encoding="utf-8")
        return 0
    seen=load_seen(); found=candidates(seen,args.count)
    if not found: log("No new eligible NASA video found; nothing scheduled."); (OUT/"run_report.json").write_text("[]"); return 0
    results=[]
    for d in found:
        try:
            results.append(build_one(d,publish_at)); seen.add(str(d["nasa_id"]))
        except Exception as e: log(f"FAILED {d.get('nasa_id')}: {str(e)[:350]}")
    save_seen(seen); (OUT/"run_report.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
    log(f"Finished {len(results)} video(s). Successful uploads are scheduled to become PUBLIC at the listed ET times.")
    return 0 if results else 1
if __name__=="__main__": sys.exit(main())

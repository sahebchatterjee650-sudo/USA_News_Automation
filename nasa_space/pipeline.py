"""NASA-to-Shorts pipeline. All uploads are PRIVATE drafts only."""
from __future__ import annotations
import argparse, asyncio, html, json, os, re, subprocess, sys, tempfile
from datetime import datetime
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
def usable(d):
    title=clean(d.get("title","")); desc=clean(d.get("description",""))
    if len(title)<8 or len(desc)<60: return False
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
    return sorted(candidates,key=lambda x:("orig" in x.lower(),"large" in x.lower()),reverse=True)[0]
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
            try: url=mp4_for(nid)
            except Exception as e: log(f"Manifest failed {nid}: {str(e)[:120]}"); stats["no_mp4"]+=1; continue
            if not url or urlparse(url).scheme!="https":
                stats["no_mp4"]+=1
                continue
            d["_asset_url"]=url; d["_nasa_page"]=f"https://images.nasa.gov/details/{nid}"; d["_query"]=q
            found.append(d); checked.add(nid); stats["eligible"]+=1
            if len(found)>=count:
                log(f"NASA candidate diagnostics: {stats}")
                return found
    log(f"NASA candidate diagnostics: {stats}")
    return found
def script_for(d):
    title=clean(d.get("title","NASA Space Discovery")).rstrip(". ")
    desc=clean(d.get("description",""))
    parts=[x.strip() for x in re.split(r"(?<=[.!?])\s+",desc) if len(x.strip())>25]
    excerpt=[]; n=0
    for p in parts:
        if n+len(p.split())>78: break
        excerpt.append(p); n+=len(p.split())
        if n>=48: break
    factual=" ".join(excerpt) or " ".join(desc.split()[:65])
    cta=("What would you like to learn about next? Comment below. "
         "The next video could be made for you. Subscribe to Digital Orbit "
         "for more amazing space discoveries.")
    return re.sub(r"\s+"," ",f"Look beyond Earth. {title}. {factual} "
                  f"This footage comes from NASA's public media library. {cta}").strip()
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
    with S.get(url,stream=True,timeout=(25,180)) as r:
        r.raise_for_status()
        size=0
        with path.open("wb") as handle:
            for chunk in r.iter_content(1024*1024):
                if chunk:
                    size+=len(chunk)
                    if size>450*1024*1024:
                        raise RuntimeError("Source exceeds 450 MB safety limit")
                    handle.write(chunk)
    if path.stat().st_size<100000:
        raise RuntimeError("Source video is unexpectedly small")

def render(src,audio,srt,out,dur):
    sub=str(srt.resolve()).replace("\\","/").replace(":",r"\:")
    # Full-width landscape picture, with subtitles isolated in a lower panel.
    style=("FontName=DejaVu Sans,FontSize=10,Bold=1,"
           "PrimaryColour=&H00FFFFFF,OutlineColour=&H0010182A,"
           "BackColour=&HE6101A32,BorderStyle=3,Outline=1,Shadow=0,"
           "Alignment=2,MarginV=420,MarginL=120,MarginR=120")
    graph=(
        "color=c=#07152F:s=1080x1920:d=60[base];"
        "[base]drawbox=x=20:y=300:w=1040:h=1320:color=#153A66@1:t=fill,"
        "drawbox=x=27:y=307:w=1026:h=1306:color=#19D3FF@1:t=6,"
        "drawbox=x=36:y=316:w=1008:h=1288:color=#A855F7@1:t=3,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "text='DIGITAL ORBIT':fontcolor=white:fontsize=44:"
        "box=1:boxcolor=#102A50@1:boxborderw=15:x=(w-text_w)/2:y=95,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:"
        "text='SPACE  |  SCIENCE  |  DISCOVERY':fontcolor=#55DDF5:fontsize=23:"
        "x=(w-text_w)/2:y=190,"
        "drawbox=x=40:y=390:w=1000:h=585:color=#102A50@1:t=fill,"
        "drawbox=x=40:y=1000:w=1000:h=480:color=#0B1930@1:t=fill,"
        "drawbox=x=40:y=1000:w=1000:h=5:color=#19D3FF@1:t=fill[canvas];"
        "[0:v]scale=1020:574:force_original_aspect_ratio=decrease,"
        "setsar=1,pad=1020:574:(ow-iw)/2:(oh-ih)/2:color=#07152F[landscape];"
        "[canvas][landscape]overlay=x=30:y=395:shortest=1[framed];"
        f"[framed]subtitles='{sub}':force_style='{style}'[v]"
    )
    subprocess.run(["ffmpeg","-y","-i",str(src),"-i",str(audio),
        "-filter_complex",graph,"-map","[v]","-map","1:a:0",
        "-t",f"{dur:.2f}","-c:v","libx264","-preset","veryfast","-crf","23",
        "-pix_fmt","yuv420p","-c:a","aac","-b:a","128k",
        "-movflags","+faststart","-shortest",str(out)],
        check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    if out.stat().st_size<100000: raise RuntimeError("Rendered MP4 too small")

def upload_private(video,d,script):
    raw=os.getenv("YOUTUBE_TOKEN_JSON","").strip()
    if not raw: log("No YOUTUBE_TOKEN_JSON; video will be saved as an artifact only."); return None
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds=Credentials.from_authorized_user_info(json.loads(raw),["https://www.googleapis.com/auth/youtube.upload"])
    if creds.expired and creds.refresh_token: creds.refresh(Request())
    if not creds.valid: raise RuntimeError("YouTube OAuth token invalid; update YOUTUBE_TOKEN_JSON.")
    yt=build("youtube","v3",credentials=creds,cache_discovery=False)
    title=clean(d.get("title","NASA Space Discovery"))[:95]
    desc=f"{title}\n\n{script}\n\nSource: {d['_nasa_page']}\nFootage source: NASA Image and Video Library. NASA does not endorse Digital Orbit.\n#Shorts #NASA #Space #Science #DigitalOrbit"
    body={"snippet":{"title":title,"description":desc[:4900],"categoryId":"28","tags":["Digital Orbit","NASA","Space","Science","Astronomy","Shorts"]},"status":{"privacyStatus":"private","selfDeclaredMadeForKids":False}}
    req=yt.videos().insert(part="snippet,status",body=body,media_body=MediaFileUpload(str(video),mimetype="video/mp4",resumable=True),notifySubscribers=False)
    response=None
    while response is None: _,response=req.next_chunk()
    return "https://www.youtube.com/watch?v="+response["id"]
def build_one(d):
    nid=str(d["nasa_id"]); title=clean(d.get("title","space"))
    stem="nasa_"+nid+"_"+re.sub(r"[^A-Za-z0-9_-]+","_",title)[:45]
    out=OUT/(stem+".mp4"); script=script_for(d)
    (OUT/(stem+".txt")).write_text(script+"\n",encoding="utf-8")
    meta={"nasa_id":nid,"title":title,"date_created":d.get("date_created"),"nasa_page":d["_nasa_page"],"asset_url":d["_asset_url"],"search_query":d["_query"],"rights_note":"Automated metadata screening only; human rights review required before public release."}
    (OUT/(stem+".json")).write_text(json.dumps(meta,indent=2),encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="do-nasa-") as td:
        td=Path(td); src=td/"source.mp4"; aud=td/"voice.mp3"; srt=td/"captions.srt"
        download(d["_asset_url"],src); asyncio.run(voice(script,aud))
        dur=min(58.0,max(25.0,duration(aud))); captions(script,dur,srt); render(src,aud,srt,out,dur)
    private_url=upload_private(out,d,script)
    return {"nasa_id":nid,"title":title,"video":str(out),"private_youtube_url":private_url,"nasa_source":d["_nasa_page"]}
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--count",type=int,choices=(1,2,3),default=1); args=ap.parse_args()
    OUT.mkdir(parents=True,exist_ok=True); seen=load_seen(); found=candidates(seen,args.count)
    if not found: log("No new eligible NASA video found; nothing uploaded."); (OUT/"run_report.json").write_text("[]"); return 0
    results=[]
    for d in found:
        try:
            results.append(build_one(d)); seen.add(str(d["nasa_id"]))
        except Exception as e: log(f"FAILED {d.get('nasa_id')}: {str(e)[:350]}")
    save_seen(seen); (OUT/"run_report.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
    log(f"Finished {len(results)} Short(s). Public publishing is disabled.")
    return 0 if results else 1
if __name__=="__main__": sys.exit(main())

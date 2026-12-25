#!/usr/bin/env python3
"""Create two source-grounded vertical Shorts from each approved long-form master."""
import asyncio, json, os, re, subprocess
from pathlib import Path
from datetime import datetime, timezone
import edge_tts

OUT=Path("longform_output"); SHORTS=OUT/"shorts"; SHORTS.mkdir(parents=True,exist_ok=True)

def log(*x): print("[LONGFORM SHORTS]",*x,flush=True)
def gemini(prompt):
    try:
        from google import genai
        from google.genai import types
    except Exception: return None
    for env in ("GOOGLE_API_KEY_1","GOOGLE_API_KEY_2","GOOGLE_API_KEY_3","GOOGLE_API_KEY"):
        key=os.getenv(env,"").strip()
        if not key: continue
        try:
            client=genai.Client(api_key=key,http_options=types.HttpOptions(timeout=120000))
            response=client.models.generate_content(model=os.getenv("GEMINI_MODEL","gemini-3.8-flash"),contents=prompt)
            raw=(response.text or "").strip()
            match=re.search(r"\{.*\}",raw,re.S)
            if match: return json.loads(match.group(0))
        except Exception as exc: log("script generation failed",type(exc).__name__,str(exc)[:180])
    return None

def shorts_originality_gate(script,existing_scripts):
    """Reject repeated Shorts scripts so each clip contributes a distinct angle."""
    words=re.findall(r"[a-z0-9']+",(script or "").lower())
    if len(words)<45 or len(set(words))/max(1,len(words))<0.38:
        return False,"short script lacks sufficient substance or vocabulary variety"
    shingles={tuple(words[i:i+4]) for i in range(max(0,len(words)-3))}
    for previous in existing_scripts:
        prior_words=re.findall(r"[a-z0-9']+",str(previous or "").lower())
        if len(prior_words)<35:
            continue
        prior_shingles={tuple(prior_words[i:i+4]) for i in range(max(0,len(prior_words)-3))}
        similarity=len(shingles & prior_shingles)/max(1,len(shingles | prior_shingles))
        if similarity>=0.35:
            return False,f"near-duplicate Short script ({similarity:.2f})"
    return True,"distinct Short script"

def stamp(seconds):
    cs=max(0,int(seconds*100)); h,cs=divmod(cs,360000); m,cs=divmod(cs,6000); s,cs=divmod(cs,100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"

def build_captions(script,duration,path):
    words=script.split()
    chunks=[" ".join(words[i:i+5]) for i in range(0,len(words),5)]
    total=sum(max(1,len(x.split())) for x in chunks); cursor=0.0; lines=[]
    for i,chunk in enumerate(chunks,1):
        weight=max(1,len(chunk.split()))
        end=duration if i==len(chunks) else cursor+duration*weight/total
        safe=chunk.replace("{",r"\{").replace("}",r"\}")
        lines.append(f"Dialogue: 0,{stamp(cursor)},{stamp(end)},Shorts,,0,0,0,,{{\\an5\\pos(540,1510)}}{safe}")
        cursor=end
    content="""[Script Info]
Title: Digital Orbit Shorts
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Shorts,DejaVu Sans,54,&H00FFFFFF,&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,0,0,1,4,2,5,70,70,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""+ "\n".join(lines)+"\n"
    path.write_text(content,encoding="utf-8-sig")

def render(master,script,index,slug,title):
    # Keep each Short's MP4 filename tied to its actual story/title, not a generic number.
    safe_slug=re.sub(r"[^a-z0-9]+","-",str(slug).lower()).strip("-")[:65].strip("-") or "digital-orbit-story"
    audio=SHORTS/f"{safe_slug}-short-{index}.mp3"; ass=SHORTS/f"{safe_slug}-short-{index}.ass"; video=SHORTS/f"{safe_slug}-short-{index}.mp4"
    asyncio.run(edge_tts.Communicate(script,"en-US-AndrewNeural",rate="-10%").save(str(audio)))
    if not audio.exists() or audio.stat().st_size<3000: raise RuntimeError("Shorts narration audio missing")
    probe=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(audio)],capture_output=True,text=True,check=True,timeout=30)
    duration=float(probe.stdout.strip())
    from news_quality_gate import validate_shorts_duration
    ok,reason=validate_shorts_duration(duration)
    if not ok: raise RuntimeError("Shorts duration gate: "+reason)
    build_captions(script,duration,ass)
    master_probe=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(master)],capture_output=True,text=True,check=True,timeout=30)
    master_duration=float(master_probe.stdout.strip())
    seek=min(max(0.0,(int(index)-1)*max(duration,30.0)),max(0.0,master_duration-duration-1.0))
    cover=SHORTS/f"{slug}_{index}_cover.jpg"
    frame=SHORTS/f"{slug}_{index}_frame.jpg"
    subprocess.run(["ffmpeg","-y","-ss",f"{seek:.2f}","-i",str(master),"-frames:v","1","-q:v","2",str(frame)],check=True,capture_output=True,timeout=120)
    from PIL import Image,ImageDraw,ImageFont
    image=Image.open(frame).convert("RGB").resize((1080,1920),Image.Resampling.LANCZOS)
    draw=ImageDraw.Draw(image,"RGBA")
    draw.rectangle((0,0,1080,1920),fill=(3,10,24,75))
    draw.rounded_rectangle((54,250,1026,940),radius=42,fill=(3,12,28,210),outline=(255,255,255,110),width=4)
    font_path="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    font=ImageFont.truetype(font_path,78)
    words=title.split(); lines=[]; line=""
    for word in words:
        candidate=(line+" "+word).strip()
        if draw.textbbox((0,0),candidate,font=font)[2] > 850 and line:
            lines.append(line); line=word
        else: line=candidate
    if line: lines.append(line)
    y=390
    for line in lines[:5]:
        draw.text((110,y),line,font=font,fill=(255,255,255,255),stroke_width=3,stroke_fill=(0,0,0,230))
        y+=105
    draw.text((110,850),"DIGITAL ORBIT",font=ImageFont.truetype(font_path,42),fill=(255,210,70,255))
    image.save(cover,"JPEG",quality=94,optimize=True)
    frame.unlink(missing_ok=True)
    ass_path=ass.resolve().as_posix().replace("\\","\\\\").replace(":","\\:").replace("'","\\'")
    vf=("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,"
        "eq=contrast=1.04:saturation=1.08,unsharp=5:5:0.3:3:3:0.1,"
        f"ass=filename='{ass_path}':fontsdir='/usr/share/fonts/truetype/dejavu',"
        "drawbox=x=0:y=0:w=1080:h=180:color=0x061426@0.82:t=fill,"
        "drawtext=text='DIGITAL ORBIT':fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
        "fontsize=48:fontcolor=white:x=48:y=55,"
        "drawbox=x=0:y=1770:w=1080:h=150:color=0x061426@0.82:t=fill,"
        "drawtext=text='FULL STORY ON DIGITAL ORBIT':fontfile='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf':"
        "fontsize=32:fontcolor=white:x=(w-text_w)/2:y=1820")
    subprocess.run(["ffmpeg","-y","-ss",f"{seek:.2f}","-stream_loop","-1","-i",str(master),"-i",str(audio),"-vf",vf,
        "-map","0:v:0","-map","1:a:0","-t",str(duration),"-c:v","libx264","-preset","veryfast",
        "-crf","22","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-movflags","+faststart",str(video)],
        check=True,capture_output=True,timeout=900)
    check=subprocess.run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(video)],capture_output=True,text=True,check=True,timeout=30)
    if float(check.stdout.strip())<25 or video.stat().st_size<100000: raise RuntimeError("Rendered Shorts failed media validation")
    return video,cover

def main():
    upload=os.getenv("LONGFORM_SHORTS_UPLOAD_ENABLED","false").lower()=="true"
    metas=sorted(OUT.glob("*.json"))
    created=[]; idx=0
    existing_scripts=[]
    for prior_path in SHORTS.glob("*.json"):
        try:
            prior=json.loads(prior_path.read_text(encoding="utf-8"))
            if prior.get("script"): existing_scripts.append(prior["script"])
            for prior_video in prior.get("videos",[]):
                if isinstance(prior_video,dict) and prior_video.get("script"):
                    existing_scripts.append(prior_video["script"])
        except Exception:
            continue
    for meta_path in metas:
        try: meta=json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception: continue
        if meta.get("seo_gate")!="PASS" or not meta.get("narration"): continue
        master=meta_path.with_suffix(".mp4")
        if not master.exists() or master.stat().st_size<1_000_000: continue
        source_url=(meta.get("assets") or [{}])[0].get("url","")
        for variation in (1,2):
            prompt=f"""Create one original YouTube Short script based ONLY on the supplied narration and title. Return JSON with keys title and script. Script must be 55-80 spoken English words, 30-55 seconds, strong factual hook in first sentence, standalone and understandable, no invented facts, no new numbers or quotes, no misleading urgency. Variation {variation} must use a different verified angle. Title 35-75 characters and accurate. TITLE: {meta.get('title','')} NARRATION: {meta['narration']}"""
            draft=gemini(prompt)
            if not isinstance(draft,dict): log("skip; no generated script",meta_path.name,variation); continue
            title=" ".join(str(draft.get("title","")).split()).strip()
            script=" ".join(str(draft.get("script","")).split()).strip()
            if not 55<=len(script.split())<=80 or not 20<=len(title)<=100:
                log("skip; script/title length failed",meta_path.name,variation); continue
            ok,reason=shorts_originality_gate(script,existing_scripts+[x.get("script","") for x in created])
            if not ok:
                log("skip; Shorts originality gate failed",meta_path.name,variation,reason); continue
            idx+=1; slug=re.sub(r"[^a-z0-9]+","_",title.lower()).strip("_")[:42] or "story"
            try:
                video,cover=render(master,script,idx,slug,title)
                result={"master":master.name,"title":title,"script":script,"video":video.name,"thumbnail":cover.name,
                        "source_url":source_url,"seo_gate":"PENDING_UPLOAD_QC","originality_gate":"PASS","created_utc":datetime.now(timezone.utc).isoformat()}
                # Upload routine rebuilds description/tags from the title and narration and enforces its own SEO gate.
                if upload:
                    from youtube_upload import upload_video
                    result["upload"]=upload_video(video,title,source_url,index=idx-1,
                        contains_synthetic_media=False,publish_immediately=False,script_text=script,thumbnail_path=cover)
                    result["seo_gate"]="PASS"
                    if os.getenv("INSTAGRAM_AUTO_PUBLISH", "false").strip().lower() in ("1", "true", "yes", "on"):
                        try:
                            from instagram_reels import publish_instagram_reel
                            instagram_caption = (
                                f"{title}\\n\\n{script[:900]}\\n\\n"
                                f"Source: {source_url}\\n\\n#DigitalOrbit #Documentary #Reels"
                            )
                            result["instagram"] = publish_instagram_reel(
                                video, instagram_caption, is_ai_generated=False
                            )
                        except Exception as instagram_error:
                            log("Instagram publish deferred", title, type(instagram_error).__name__, str(instagram_error)[:250])
                (video.with_suffix(".json")).write_text(json.dumps(result,indent=2),encoding="utf-8")
                created.append(result); log("created",video.name,"uploaded" if upload else "not uploaded")
            except Exception as exc: log("Shorts failed",title,type(exc).__name__,str(exc)[:250])
    summary={"created":len(created),"upload_enabled":upload,"videos":created,"generated_utc":datetime.now(timezone.utc).isoformat()}
    (SHORTS/"shorts_report.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
    log("finished",len(created),"Shorts")
if __name__=="__main__": main()

#!/usr/bin/env python3
"""Read-only channel analytics feedback for Digital Orbit."""
import json, os, re
from collections import defaultdict
from datetime import date, timedelta, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

OUT=Path("longform_output"); OUT.mkdir(exist_ok=True)
ET=ZoneInfo("America/New_York")

def service():
    raw=os.getenv("YOUTUBE_ANALYTICS_TOKEN_JSON","").strip()
    if not raw: raise RuntimeError("Missing YOUTUBE_ANALYTICS_TOKEN_JSON")
    creds=Credentials.from_authorized_user_info(json.loads(raw),["https://www.googleapis.com/auth/yt-analytics.readonly"])
    if creds.expired and creds.refresh_token: creds.refresh(Request())
    if not creds.valid: raise RuntimeError("YouTube Analytics OAuth is invalid or expired")
    return build("youtubeAnalytics","v2",credentials=creds,cache_discovery=False)

def youtube():
    raw=os.getenv("YOUTUBE_TOKEN_JSON","").strip()
    if not raw: raise RuntimeError("Missing YOUTUBE_TOKEN_JSON")
    scopes=["https://www.googleapis.com/auth/youtube.readonly"]
    creds=Credentials.from_authorized_user_info(json.loads(raw),scopes)
    if creds.expired and creds.refresh_token: creds.refresh(Request())
    if not creds.valid: raise RuntimeError("YouTube read-only OAuth is invalid")
    return build("youtube","v3",credentials=creds,cache_discovery=False)

def main():
    from growth_quality import classify_topic
    yt=youtube(); channel=yt.channels().list(part="id,contentDetails",mine=True).execute().get("items",[])
    if not channel: raise RuntimeError("Authorized YouTube channel not found")
    channel_id=channel[0]["id"]; playlist=channel[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids=[]; token=None
    for _ in range(6):
        page=yt.playlistItems().list(part="contentDetails,snippet",playlistId=playlist,maxResults=50,pageToken=token).execute()
        ids.extend([(x.get("contentDetails") or {}).get("videoId") for x in page.get("items",[])])
        token=page.get("nextPageToken")
        if not token: break
    ids=list(dict.fromkeys(x for x in ids if x))[:250]
    videos=[]
    for start in range(0,len(ids),50):
        response=yt.videos().list(part="snippet,statistics",id=",".join(ids[start:start+50]),maxResults=50).execute()
        videos.extend(response.get("items",[]))
    end=date.today()-timedelta(days=2); start=end-timedelta(days=27)
    api=service()
    report=api.reports().query(ids=f"channel=={channel_id}",startDate=start.isoformat(),endDate=end.isoformat(),
        metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,subscribersGained",
        dimensions="video",sort="-views",maxResults=200).execute()
    header=[x.get("name") for x in report.get("columnHeaders",[])]
    rows=report.get("rows",[]) or []
    metric_by_id={}
    for row in rows:
        d=dict(zip(header,row)); metric_by_id[str(d.get("video"))]=d
    topic_stats=defaultdict(lambda:{"videos":0,"views":0,"retention_sum":0.0,"retention_n":0,"watch_minutes":0.0})
    hour_stats=defaultdict(lambda:{"videos":0,"views":0,"retention_sum":0.0,"retention_n":0})
    video_rows=[]
    for v in videos:
        vid=v.get("id"); sn=v.get("snippet") or {}; title=sn.get("title","")
        m=metric_by_id.get(vid)
        if not m: continue
        category,_,_=classify_topic(title,sn.get("description",""))
        views=int(m.get("views") or 0); retention=float(m.get("averageViewPercentage") or 0)
        ts=topic_stats[category]; ts["videos"]+=1; ts["views"]+=views; ts["watch_minutes"]+=float(m.get("estimatedMinutesWatched") or 0)
        if retention>0: ts["retention_sum"]+=retention; ts["retention_n"]+=1
        published=sn.get("publishedAt","")
        try:
            hour=datetime.fromisoformat(published.replace("Z","+00:00")).astimezone(ET).hour
            hs=hour_stats[hour]; hs["videos"]+=1; hs["views"]+=views
            if retention>0: hs["retention_sum"]+=retention; hs["retention_n"]+=1
        except Exception: hour=None
        video_rows.append({"id":vid,"title":title,"category":category,"views_28d":views,
            "average_view_percentage":round(retention,2),"average_view_duration_seconds":float(m.get("averageViewDuration") or 0),
            "published_at":published,"published_hour_et":hour})
    topics=[]
    for name,x in topic_stats.items():
        avg=x["views"]/max(1,x["videos"]); ret=x["retention_sum"]/max(1,x["retention_n"])
        x["average_views"]=round(avg,1); x["average_view_percentage"]=round(ret,2)
        # Require a minimum of 2 measured videos before influencing editorial ranking.
        x["score"]=round((avg**0.5)*max(0.25,min(1.5,ret/50)),2) if x["videos"]>=2 else 0
        topics.append({"category":name,**x})
    topics.sort(key=lambda x:x["score"],reverse=True)
    hours=[]
    for hour,x in hour_stats.items():
        ret=x["retention_sum"]/max(1,x["retention_n"])
        hours.append({"hour_et":hour,**x,"average_views":round(x["views"]/max(1,x["videos"]),1),
                      "average_view_percentage":round(ret,2)})
    qualified=[x for x in hours if x["videos"]>=5]
    qualified.sort(key=lambda x:(x["average_views"]*max(.5,x["average_view_percentage"]/50)),reverse=True)
    payload={"generated_utc":datetime.now(timezone.utc).isoformat(),"period_start":start.isoformat(),"period_end":end.isoformat(),
      "data_source":"YouTube Analytics API v2 read-only OAuth; own channel only",
      "video_sample_count":len(video_rows),"topic_performance":topics,
      "recommended_topics":[x["category"] for x in topics if x["score"]>0][:5],
      "publishing_hours":hours,"recommended_hours_et":[x["hour_et"] for x in qualified[:5]],
      "minimum_hour_sample":5,"videos":video_rows,
      "caveats":["Topic scores are directional, not forecasts.","Publishing-hour recommendations require at least five measured videos per hour; otherwise the pipeline uses exploration/default slots.","Latest two days are excluded for reporting latency."]}
    (OUT/"analytics_feedback.json").write_text(json.dumps(payload,indent=2),encoding="utf-8")
    (OUT/"analytics_feedback.md").write_text("# Digital Orbit — Analytics feedback\n\n"+json.dumps(payload,indent=2),encoding="utf-8")
    print("[ANALYTICS FEEDBACK] saved; measured videos:",len(video_rows),"topics:",len(topics),"qualified ET hours:",len(qualified))
if __name__=="__main__": main()

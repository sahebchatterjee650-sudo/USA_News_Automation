import os, re, json, time, asyncio, subprocess, traceback
from pathlib import Path
from datetime import datetime, timedelta, timezone
import requests, edge_tts
from footage_policy import is_approved_video_source

OUT=Path("longform_output"); OUT.mkdir(exist_ok=True)
NASA="https://images-api.nasa.gov"; DVIDS="https://api.dvidshub.net"
UA="DigitalOrbitLongform/1.0"
MAX_MB=int(os.getenv("LONGFORM_MAX_DOWNLOAD_MB","400"))

def log(*x): print("[LONGFORM]",*x,flush=True)
def clean(x): return re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",str(x or ""))).strip()
def gemini(prompt):
    """Generate source-grounded long-form narration; try Gemini keys, then Groq backup."""
    try:
        from google import genai
        from google.genai import types
        for name in ("GOOGLE_API_KEY_1","GOOGLE_API_KEY_2","GOOGLE_API_KEY_3","GOOGLE_API_KEY"):
            key=os.getenv(name,"").strip()
            if not key: continue
            try:
                c=genai.Client(api_key=key,http_options=types.HttpOptions(timeout=180000))
                t=(c.models.generate_content(model=os.getenv("LONGFORM_GEMINI_MODEL",os.getenv("GEMINI_MODEL","gemini-3.8-flash")),contents=prompt).text or "").strip()
                if 450 <= len(t.split()) <= 1000 and "SKIP_STORY" not in t:
                    log("Narration generated with Gemini")
                    return t
                log("Gemini returned an unusable narration; trying next configured provider")
            except Exception as e:
                log("Gemini:",type(e).__name__,str(e)[:160])
    except Exception as e:
        log("Gemini client unavailable:",type(e).__name__,str(e)[:120])

    groq_key=os.getenv("GROQ_API_KEY","").strip()
    if groq_key:
        try:
            response=requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization":"Bearer "+groq_key,"Content-Type":"application/json"},
                json={
                    "model":os.getenv("LONGFORM_GROQ_MODEL","openai/gpt-oss-120b"),
                    "messages":[
                        {"role":"system","content":"You are a careful documentary scriptwriter. Use only supplied source facts. Never invent dates, numbers, quotes, motives or consequences. If the source cannot support a detailed narration, return exactly SKIP_STORY."},
                        {"role":"user","content":prompt}
                    ],
                    "temperature":0.35,
                    "max_tokens":1800
                },
                timeout=150
            )
            response.raise_for_status()
            payload=response.json()
            t=(payload.get("choices") or [{}])[0].get("message",{}).get("content","").strip()
            if 450 <= len(t.split()) <= 1000 and "SKIP_STORY" not in t:
                log("Narration generated with Groq backup")
                return t
            log("Groq returned an unusable narration; source safely skipped")
        except Exception as e:
            log("Groq backup:",type(e).__name__,str(e)[:180])
    else:
        log("GROQ_API_KEY missing; no AI narration fallback available")
    return ""
def get_nasa():
    out=[]; seen=set()
    for q in ["NASA Artemis mission rocket spacecraft","NASA space telescope discovery","NASA International Space Station science","NASA administrator interview press conference","NASA astronaut interview media briefing","NASA scientist interview mission update"]:
        try:
            j=requests.get(NASA+"/search",params={"q":q,"media_type":"video","page_size":20},timeout=25).json()
            for it in j.get("collection",{}).get("items",[]):
                d=(it.get("data") or [{}])[0]; nid=d.get("nasa_id")
                if not nid or nid in seen or not it.get("href"): continue
                seen.add(nid); out.append({"source":"NASA","id":nid,"title":clean(d.get("title")),"description":clean(d.get("description"))[:4000],"manifest":it["href"],"url":"https://images.nasa.gov/details/"+nid,"date":d.get("date_created",""),"center":clean(d.get("center")),"creator":clean(d.get("secondary_creator")),"photographer":clean(d.get("photographer")),"rights_note":clean(d.get("copyright"))})
        except Exception as e: log("NASA search:",type(e).__name__,str(e)[:140])
    return out
def get_dvids():
    """Search DVIDS and enrich each candidate BEFORE the rights gate is evaluated."""
    key=os.getenv("DVIDS_API_KEY","").strip()
    if not key: log("DVIDS_API_KEY missing"); return []
    out=[]; seen=set(); detail_ok=0; rights_metadata=0; mp4_count=0
    queries=("US Space Force satellite space technology","US military aircraft training operations",
             "US military official interview press conference","US Department of Defense media briefing interview",
             "US service member expert interview public affairs")
    for q in queries:
        try:
            response=requests.get(DVIDS+"/search",
                params={"api_key":key,"q":q,"type":"video","max_results":15,"sort":"publishdate",
                        "sortdir":"desc","short_description_length":300},
                headers={"User-Agent":UA,"Accept":"application/json"},timeout=30)
            response.raise_for_status(); payload=response.json()
            for x in payload.get("results",[]):
                aid=str(x.get("id",""))
                if not aid.startswith("video:") or aid in seen: continue
                if len(clean(x.get("short_description")).split()) < 12: continue
                seen.add(aid)
                item={"source":"DVIDS","id":aid,"title":clean(x.get("title")),
                      "description":clean(x.get("short_description"))[:4000],
                      "url":x.get("url",""),"date":x.get("date_published",""),
                      "credit":clean(x.get("credit")),"rights_note":"","direct_url":""}
                try:
                    detail_response=requests.get(DVIDS+"/asset",
                        params={"api_key":key,"id":aid},
                        headers={"User-Agent":UA,"Accept":"application/json"},timeout=30)
                    detail_response.raise_for_status()
                    details=(detail_response.json().get("results") or {})
                    if not isinstance(details,dict): details={}
                    detail_ok+=1
                    item["title"]=clean(details.get("title") or item["title"])
                    item["description"]=clean(details.get("description") or details.get("short_description") or item["description"])[:4000]
                    item["url"]=details.get("url") or item["url"]
                    item["date"]=details.get("date_published") or item["date"]
                    raw_credit=details.get("credit") or item["credit"]
                    if isinstance(raw_credit,list):
                        credit_names=[]
                        for credit_item in raw_credit:
                            if isinstance(credit_item,dict):
                                person=clean(" ".join(x for x in (credit_item.get("rank"),credit_item.get("name")) if x))
                                if person: credit_names.append(person)
                        item["credit"]="; ".join(credit_names) or clean(details.get("unit_name") or item["credit"])
                    else:
                        item["credit"]=clean(raw_credit or details.get("unit_name"))
                    rights_parts=[clean(details.get(k)) for k in ("copyright","rights","usage","usage_terms","license")]
                    item["rights_note"]=" | ".join(v for v in rights_parts if v)
                    # DVIDS states API media is free for commercial use and its
                    # copyright policy says media is public domain unless another
                    # copyright status is indicated. Inspect the individual asset
                    # page for explicit exceptions before relying on that default.
                    page_url=item.get("url","")
                    if page_url.startswith("https://www.dvidshub.net/"):
                        try:
                            page=requests.get(page_url,headers={"User-Agent":UA},timeout=20)
                            page.raise_for_status()
                            page_text=clean(re.sub(r"<script[^>]*>.*?</script>|<style[^>]*>.*?</style>"," ",page.text,flags=re.I|re.S))
                            explicit=re.findall(r"copyrighted material|all rights reserved|used with permission|permission required|third.party copyright|copyright owner[^.]{0,180}",page_text,re.I)
                            if explicit:
                                item["rights_note"]+=" | Asset page restriction: "+"; ".join(dict.fromkeys(explicit))
                            elif not item["rights_note"]:
                                item["rights_note"]="DVIDS API terms permit commercial use; DVIDS copyright policy: public domain unless another copyright status is indicated; individual asset page checked and no explicit exception found."
                        except Exception as page_error:
                            # If the asset page cannot be inspected and API metadata
                            # has no explicit rights statement, fail closed.
                            if not item["rights_note"]:
                                item["rights_note"]="Asset page rights status could not be verified."
                            log("DVIDS asset page rights check unavailable",type(page_error).__name__)
                    if item["rights_note"]: rights_metadata+=1
                    files=details.get("files") or []
                    choices=[]
                    for asset_file in files:
                        if not isinstance(asset_file,dict): continue
                        u=asset_file.get("src") or asset_file.get("url") or ""
                        try: size=int(asset_file.get("size") or 0)
                        except (TypeError,ValueError): size=0
                        if (u.startswith("https://") and ".mp4" in u.lower().split("?")[0]
                                and (not size or size<=MAX_MB*1024*1024)):
                            choices.append((int(asset_file.get("height") or 0),u))
                    choices.sort(reverse=True)
                    if choices:
                        item["direct_url"]=choices[0][1]; mp4_count+=1
                except Exception as e:
                    log("DVIDS asset metadata unavailable; candidate will not pass rights gate",aid,type(e).__name__,str(e)[:100])
                out.append(item)
        except Exception as e: log("DVIDS search:",type(e).__name__,str(e)[:140])
    log("DVIDS search candidates",len(out),"asset details",detail_ok,
        "with rights metadata",rights_metadata,"with MP4",mp4_count)
    return out

def get_noaa():
    """Search NOAA Ocean Exploration's official WordPress media library for published video files."""
    base="https://oceanexplorer.noaa.gov"
    api=base+"/wp-json/wp/v2"
    queries=("deep sea exploration","ROV underwater","ocean expedition","coral seamount",
             "shipwreck ocean","NOAA Ocean Exploration")
    out=[]; seen=set(); records=0; mp4_count=0; rejected=0
    for query in queries:
        try:
            response=requests.get(api+"/media",
                params={"search":query,"media_type":"video","per_page":100,"page":1,
                        "_fields":"id,date,link,title,caption,description,source_url,mime_type,media_details,post"},
                headers={"User-Agent":UA,"Accept":"application/json"},timeout=35)
            if response.status_code==404:
                log("NOAA media REST endpoint unavailable; official multimedia source skipped")
                return []
            response.raise_for_status()
            rows=response.json()
            if not isinstance(rows,list): continue
            records+=len(rows)
            for media in rows:
                if not isinstance(media,dict): continue
                mime=str(media.get("mime_type") or "").lower()
                direct=media.get("source_url") or ""
                if not mime.startswith("video/") or not direct.startswith("https://"): continue
                if not re.search(r"\.(mp4|mov|m4v)(?:$|\?)",direct,re.I): continue
                if "oceanexplorer.noaa.gov" not in direct.lower(): continue
                if direct in seen: continue
                mp4_count+=1
                title=clean((media.get("title") or {}).get("rendered") if isinstance(media.get("title"),dict) else media.get("title"))
                caption=clean((media.get("caption") or {}).get("rendered") if isinstance(media.get("caption"),dict) else media.get("caption"))
                description=clean((media.get("description") or {}).get("rendered") if isinstance(media.get("description"),dict) else media.get("description"))
                # Pull the parent article when WordPress supplies one; it often carries
                # expedition context needed for a source-grounded long-form script.
                parent_id=media.get("post")
                parent_url=""
                if parent_id:
                    try:
                        parent_response=requests.get(api+"/posts/"+str(int(parent_id)),
                            params={"_fields":"link,title,excerpt,content,date"},
                            headers={"User-Agent":UA},timeout=20)
                        if parent_response.ok:
                            parent=parent_response.json()
                            title=clean((parent.get("title") or {}).get("rendered")) or title
                            parent_text=clean((parent.get("content") or {}).get("rendered") or
                                              (parent.get("excerpt") or {}).get("rendered"))
                            description=(parent_text+" "+description+" "+caption).strip()
                            parent_url=parent.get("link") or ""
                    except Exception as e:
                        log("NOAA parent context unavailable",type(e).__name__)
                combined=" ".join((caption,description))
                if re.search(r"\bcopyright\b|all rights reserved|permission required|used with permission|third.party copyright",combined,re.I):
                    rejected+=1
                    continue
                if not title or not caption:
                    rejected+=1
                    continue
                source_page=parent_url or media.get("link") or base+"/multimedia/"
                seen.add(direct)
                out.append({"source":"NOAA","id":str(media.get("id") or direct),
                    "title":title,"description":(description+" "+caption)[:4000],
                    "url":source_page,"direct_url":direct,"date":media.get("date",""),
                    "caption":caption,
                    "credit":"NOAA Ocean Exploration",
                    "rights_note":"NOAA Ocean Exploration policy: site media is public domain unless the individual caption states a reuse exception; individual caption reviewed and no exception found."})
        except requests.HTTPError as e:
            status=e.response.status_code if e.response is not None else "unknown"
            log("NOAA media API HTTP error",status,query)
        except Exception as e:
            log("NOAA media search:",query,type(e).__name__,str(e)[:140])
    log("NOAA official media API records",records,"video files",mp4_count,
        "rights/metadata rejected",rejected,"eligible candidates",len(out))
    return out

def _walk_media(obj):
    """Yield dicts nested in heterogeneous official media API responses."""
    if isinstance(obj,dict):
        yield obj
        for value in obj.values():
            yield from _walk_media(value)
    elif isinstance(obj,list):
        for value in obj:
            yield from _walk_media(value)

def _direct_mp4(obj):
    """Return an HTTPS MP4 URL only when an API exposes one explicitly."""
    for node in _walk_media(obj):
        for key,value in node.items():
            if isinstance(value,str) and value.startswith("https://") and ".mp4" in value.lower().split("?")[0]:
                return value
    return ""

def get_cdc():
    """CDC Content Services API; CDC B-roll is public domain, credit CDC."""
    out=[]; seen=set()
    for q in ("CDC in the field","CDC operations and facilities","outbreaks diseases"):
        try:
            j=requests.get("https://tools.cdc.gov/api/v1/resources/media",
                params={"q":q,"format":"json","mediatype":"Video"},headers={"User-Agent":UA},timeout=25).json()
            for node in _walk_media(j):
                title=clean(node.get("title") or node.get("name"))
                url=_direct_mp4(node)
                if not title or not url or url in seen: continue
                seen.add(url)
                out.append({"source":"CDC","id":url,"title":title,
                    "description":clean(node.get("description") or node.get("summary") or title)[:4000],
                    "url":clean(node.get("url") or "https://www.cdc.gov/media/b-roll/"),
                    "direct_url":url,"date":clean(node.get("date") or node.get("datePublished")),
                    "credit":"CDC","rights_note":"CDC-produced B-roll; public domain"})
        except Exception as e: log("CDC search:",type(e).__name__,str(e)[:140])
    return out

def get_nps():
    """Discover NPS MP4s. The videos endpoint omits gallery-only constraintsInfo."""
    key=os.getenv("NPS_API_KEY","").strip()
    if not key:
        log("NPS_API_KEY missing; NPS source skipped")
        return []
    out=[]; seen=set(); total_seen=0; mp4_seen=0
    rejected_rights=0; missing_credit=0; invalid_versions=0
    queries=("wildlife","national parks","volcano","underwater","bison",
             "ranger","historic sites","forest fire","ocean")
    for q in queries:
        try:
            response=requests.get(
                "https://developer.nps.gov/api/v1/multimedia/videos",
                params={"q":q,"limit":50,"start":0},
                headers={"X-Api-Key":key,"User-Agent":UA,"Accept":"application/json"},
                timeout=35)
            response.raise_for_status()
            payload=response.json()
            if not isinstance(payload,dict) or not isinstance(payload.get("data"),list):
                log("NPS unexpected API response shape",q,str(payload)[:250])
                continue
            rows=payload["data"]; total_seen+=len(rows)
            for item in rows:
                if not isinstance(item,dict): continue
                title=clean(item.get("title"))
                if not title: continue
                choices=[]
                for version in (item.get("versions") or []):
                    if not isinstance(version,dict): continue
                    url=clean(version.get("url"))
                    parsed=requests.utils.urlparse(url)
                    file_type=clean(version.get("fileType")).lower()
                    is_nps_host=parsed.scheme=="https" and parsed.hostname in ("www.nps.gov","nps.gov")
                    is_mp4=("video/mp4" in file_type or bool(re.search(r"\\.mp4(?:$|\\?)",url,re.I)))
                    if not (is_nps_host and "/nps-audiovideo/" in parsed.path and is_mp4):
                        continue
                    try: size_kb=float(version.get("fileSizeKb") or 0)
                    except (TypeError,ValueError): size_kb=0
                    if size_kb and size_kb>MAX_MB*1024: continue
                    try: height=int(float(version.get("heightPixels") or 0))
                    except (TypeError,ValueError): height=0
                    choices.append((height,url,size_kb))
                if not choices:
                    invalid_versions+=1
                    continue
                mp4_seen+=1
                choices.sort(key=lambda x:(x[0],x[2]),reverse=True)
                _,direct_url,_=choices[0]
                if direct_url in seen: continue
                credit=clean(item.get("credit"))
                if not credit:
                    missing_credit+=1
                    continue
                ci=item.get("constraintsInfo") or {}
                constraint=clean(ci.get("constraint") if isinstance(ci,dict) else "")
                granting=clean(ci.get("grantingRights") if isinstance(ci,dict) else "")
                rights=clean(item.get("rights") or item.get("usage") or item.get("license") or "")
                copyright_text=clean(item.get("copyright") or "")
                rights_blob=" ".join(x for x in (constraint,granting,rights,copyright_text) if x)
                restriction=re.search(
                    r"used with permission|permission must be secured|permission required|all rights reserved|third.party copyright|copyrighted|not for commercial use|no commercial use|©",
                    rights_blob,re.I)
                if restriction:
                    rejected_rights+=1
                    continue
                if constraint or granting:
                    explicit=bool(re.search(r"\\bpublic domain\\b|\\bcc0\\b|creative commons.*\\b(by|zero)\\b",constraint+" "+rights,re.I))
                    full=bool(re.search(r"\\bfull\\b",granting,re.I))
                    if not (explicit and full):
                        rejected_rights+=1
                        continue
                    rights_basis="NPS API asset-level Public Domain/CC + Full granting rights"
                else:
                    # constraintsInfo is documented for gallery assets, not videos.
                    if not re.search(r"\\bNPS\\b|National Park Service",credit,re.I):
                        rejected_rights+=1
                        continue
                    rights_basis="NPS-produced credit; subject to NPS media policy and asset-specific restrictions"
                desc=clean(item.get("description") or item.get("descriptiveTranscript") or item.get("transcript") or title)
                if re.search(r"used with permission|permission required|all rights reserved|third.party copyright|copyrighted|©",desc,re.I):
                    rejected_rights+=1
                    continue
                seen.add(direct_url)
                related=item.get("relatedParks") or []
                park=", ".join(clean(p.get("fullName")) for p in related if isinstance(p,dict) and p.get("fullName"))
                out.append({
                    "source":"NPS","id":str(item.get("id") or direct_url),
                    "title":title,"description":(desc+(" Park: "+park if park else ""))[:4000],
                    "url":clean(item.get("permalinkUrl") or "https://www.nps.gov/"),
                    "direct_url":direct_url,"date":"","credit":credit,
                    "rights_note":rights_basis+"; "+rights_blob,
                    "granting_rights":granting,"rights_basis":rights_basis,
                    "is_broll":bool(item.get("isBRoll"))
                })
        except requests.HTTPError as e:
            status=e.response.status_code if e.response is not None else "unknown"
            body=(e.response.text[:180] if e.response is not None else "")
            log("NPS API HTTP error",status,q,body)
        except Exception as e:
            log("NPS search:",q,type(e).__name__,str(e)[:180])
    log("NPS video API diagnostics","records",total_seen,"with MP4 versions",mp4_seen,
        "invalid/no MP4 versions",invalid_versions,"rejected by rights check",rejected_rights,
        "missing credit",missing_credit,"eligible candidates",len(out))
    return out


def _nested_values(obj, keys):
    """Collect scalar metadata values for selected field names from nested API JSON."""
    found=[]
    if isinstance(obj,dict):
        for key,value in obj.items():
            if str(key).casefold() in keys and isinstance(value,(str,int,float)):
                found.append(clean(value))
            found.extend(_nested_values(value,keys))
    elif isinstance(obj,list):
        for value in obj:
            found.extend(_nested_values(value,keys))
    return [x for x in found if x]

def _mp4_candidates(obj, allowed_hosts):
    """Find direct HTTPS MP4 links in official API records, never infer a file URL."""
    found=[]
    for node in _walk_media(obj):
        for key,value in node.items():
            if not isinstance(value,str) or not value.startswith("https://"):
                continue
            parsed=requests.utils.urlparse(value)
            if parsed.hostname not in allowed_hosts:
                continue
            if ".mp4" in value.lower().split("?")[0]:
                found.append(value)
    return list(dict.fromkeys(found))

def get_usgs():
    """Search USGS ScienceBase for direct MP4s with item-level public-domain rights."""
    out=[]; seen=set()
    queries=("USGS volcano monitoring video","USGS earthquake science video",
             "USGS wildlife research video","USGS water science video",
             "USGS wildfire science video")
    for query in queries:
        try:
            response=requests.get("https://www.sciencebase.gov/catalog/items",
                params={"q":query,"format":"json","max":50,"limit":50},
                headers={"User-Agent":UA,"Accept":"application/json"},timeout=30)
            response.raise_for_status()
            payload=response.json()
            rows=payload.get("items") or payload.get("results") or []
            for record in rows:
                if not isinstance(record,dict): continue
                urls=_mp4_candidates(record,{"www.sciencebase.gov","sciencebase.gov","www.usgs.gov","usgs.gov"})
                rights=" | ".join(_nested_values(record,{"rights","license","licence","usage","accessconstraints","useconstraints"}))
                title=clean(record.get("title"))
                if not title or not urls or not re.search(r"public domain|united states government work|u\\.?s\\.? government work",rights,re.I):
                    continue
                if re.search(r"copyright|permission required|used with permission|all rights reserved|non.?commercial|third.party",rights,re.I):
                    continue
                description=clean(record.get("summary") or record.get("body") or record.get("citation") or title)
                item_id=str(record.get("id") or record.get("itemId") or urls[0])
                for direct in urls:
                    if direct in seen: continue
                    seen.add(direct)
                    out.append({"source":"USGS","id":item_id,"title":title,
                        "description":description[:4000],
                        "url":"https://www.sciencebase.gov/catalog/item/"+item_id,
                        "direct_url":direct,"date":clean(record.get("datePublished") or record.get("dateCreated")),
                        "credit":"U.S. Geological Survey","rights_note":rights})
        except Exception as e:
            log("USGS ScienceBase search:",query,type(e).__name__,str(e)[:150])
    log("USGS ScienceBase eligible MP4 assets",len(out))
    return out

def get_nara():
    """Search NARA Catalog only when its issued API key is configured; fail closed on rights."""
    key=os.getenv("NARA_API_KEY","").strip()
    if not key:
        log("NARA_API_KEY missing; NARA video search skipped. Request a read-only key from Catalog_API@nara.gov.")
        return []
    out=[]; seen=set()
    queries=('"United States" AND moving images','NASA AND moving images','presidential address AND moving images')
    for query in queries:
        try:
            response=requests.get("https://catalog.archives.gov/api/v2/records/search",
                params={"q":query,"availableOnline":"true","typeOfMaterials":"Moving Images","limit":40},
                headers={"x-api-key":key,"Accept":"application/json","User-Agent":UA},timeout=35)
            response.raise_for_status()
            payload=response.json()
            hits=((payload.get("body") or {}).get("hits") or {}).get("hits") or []
            for hit in hits:
                record=hit.get("_source") or hit
                urls=_mp4_candidates(record,{"catalog.archives.gov","www.archives.gov","archives.gov","s3.amazonaws.com"})
                rights=" | ".join(_nested_values(record,{"userestriction","userestrictions","userestrictionnote","rights","copyright","copyrightstatus"}))
                if not urls or not re.search(r"public domain|no known restrictions|unrestricted",rights,re.I):
                    continue
                if re.search(r"copyright|permission required|used with permission|restricted|donated material",rights,re.I):
                    continue
                title=clean(record.get("title") or record.get("heading") or record.get("naId") or "NARA archival moving image")
                naid=str(record.get("naId") or record.get("naid") or "")
                record_url="https://catalog.archives.gov/id/"+naid if naid else "https://catalog.archives.gov/"
                description=clean(record.get("scopeAndContentNote") or record.get("scopeAndContent") or record.get("description") or title)
                for direct in urls:
                    if direct in seen: continue
                    seen.add(direct)
                    out.append({"source":"NARA","id":naid or direct,"title":title,
                        "description":description[:4000],"url":record_url,
                        "direct_url":direct,"date":clean(record.get("productionDate") or record.get("date")),
                        "credit":"National Archives and Records Administration","rights_note":rights})
        except Exception as e:
            log("NARA Catalog search:",query,type(e).__name__,str(e)[:150])
    log("NARA Catalog eligible MP4 assets",len(out))
    return out

def get_epa():
    """Discover EPA-origin videos distributed through EPA's official DVIDS channel."""
    key=os.getenv("DVIDS_API_KEY","").strip()
    if not key:
        log("DVIDS_API_KEY missing; EPA DVIDS channel search skipped")
        return []
    out=[]; seen=set()
    for query in ("Environmental Protection Agency EPA official video","EPA water air climate press briefing"):
        try:
            response=requests.get(DVIDS+"/search",
                params={"api_key":key,"q":query,"type":"video","max_results":30,
                        "sort":"publishdate","sortdir":"desc","short_description_length":350},
                headers={"User-Agent":UA,"Accept":"application/json"},timeout=30)
            response.raise_for_status()
            for row in response.json().get("results",[]):
                aid=str(row.get("id") or "")
                if not aid.startswith("video:") or aid in seen: continue
                detail=requests.get(DVIDS+"/asset",params={"api_key":key,"id":aid},
                    headers={"User-Agent":UA,"Accept":"application/json"},timeout=30)
                detail.raise_for_status()
                asset=(detail.json().get("results") or {})
                if not isinstance(asset,dict): continue
                unit=clean(asset.get("unit_name") or asset.get("organization") or asset.get("credit"))
                if not re.search(r"environmental protection agency|\\bEPA\\b",unit,re.I): continue
                credit=clean(asset.get("credit") or unit)
                if isinstance(asset.get("credit"),list):
                    credit="; ".join(clean(x.get("name")) for x in asset["credit"] if isinstance(x,dict) and x.get("name")) or unit
                rights=" | ".join(clean(asset.get(k)) for k in ("copyright","rights","usage","usage_terms","license") if asset.get(k))
                if not re.search(r"public domain|u\\.?s\\.? government work|united states government work",rights,re.I):
                    continue
                if re.search(r"copyrighted|all rights reserved|used with permission|permission required|third.party",rights,re.I):
                    continue
                files=asset.get("files") or []
                urls=[]
                for f in files:
                    if not isinstance(f,dict): continue
                    u=f.get("src") or f.get("url") or ""
                    if u.startswith("https://") and ".mp4" in u.lower().split("?")[0]:
                        try: size=int(f.get("size") or 0)
                        except (TypeError,ValueError): size=0
                        if not size or size<=MAX_MB*1024*1024: urls.append(u)
                if not urls: continue
                direct=urls[0]
                if direct in seen: continue
                page_url=asset.get("url") or row.get("url") or ""
                if not page_url.startswith("https://www.dvidshub.net/"): continue
                seen.add(direct)
                out.append({"source":"EPA","id":aid,"title":clean(asset.get("title") or row.get("title")),
                    "description":clean(asset.get("description") or asset.get("short_description") or row.get("short_description"))[:4000],
                    "url":page_url,"direct_url":direct,"date":clean(asset.get("date_published") or row.get("date_published")),
                    "credit":credit,"rights_note":rights})
        except Exception as e:
            log("EPA DVIDS search:",type(e).__name__,str(e)[:150])
    log("EPA official DVIDS eligible MP4 assets",len(out))
    return out

def get_nsf():
    """Discover NSF toolkit MP4s, but only accept explicit public-domain/reuse permission."""
    root="https://www.nsf.gov/news/media-toolkits"
    out=[]; seen=set()
    try:
        response=requests.get(root,headers={"User-Agent":UA},timeout=30)
        response.raise_for_status()
        toolkit_urls=set()
        for node in re.findall(r'href="([^"]+)"',response.text,re.I):
            absolute=requests.compat.urljoin(root,node)
            parsed=requests.utils.urlparse(absolute)
            if parsed.scheme=="https" and parsed.hostname in ("www.nsf.gov","nsf.gov") and "/news/media-toolkits/" in parsed.path:
                toolkit_urls.add(absolute)
        for page_url in sorted(toolkit_urls)[:20]:
            try:
                page=requests.get(page_url,headers={"User-Agent":UA},timeout=25)
                page.raise_for_status()
                html=page.text
                plain=clean(re.sub(r"<script[^>]*>.*?</script>|<style[^>]*>.*?</style>"," ",html,flags=re.I|re.S))
                rights=" ".join(re.findall(r".{0,120}(?:public domain|creative commons|cc0).{0,160}",plain,re.I))
                # NSF visual-media reuse is case-by-case; require a public-domain or CC statement on the asset page.
                if not rights or not re.search(r"public domain|creative commons|cc0",rights,re.I):
                    continue
                if re.search(r"non.?commercial|no derivatives|all rights reserved|permission required",rights,re.I):
                    continue
                for raw in re.findall(r'href="([^"]+)"',html,re.I):
                    if ".mp4" not in raw.lower().split("?")[0]: continue
                    direct=requests.compat.urljoin(page_url,raw)
                    parsed=requests.utils.urlparse(direct)
                    if parsed.scheme!="https" or parsed.hostname not in ("nsf.gov","www.nsf.gov","nsf-gov-resources.nsf.gov"):
                        continue
                    if direct in seen: continue
                    seen.add(direct)
                    title=clean(re.sub(r"<[^>]+>"," ",html[max(0,html.find(raw)-500):html.find(raw)+len(raw)+200]))
                    out.append({"source":"NSF","id":direct,"title":title[:240] or "NSF video",
                        "description":plain[:4000],"url":page_url,"direct_url":direct,
                        "date":"","credit":"U.S. National Science Foundation","rights_note":rights})
            except Exception as e:
                log("NSF toolkit page skipped",page_url,type(e).__name__)
    except Exception as e:
        log("NSF toolkit discovery:",type(e).__name__,str(e)[:150])
    log("NSF explicitly cleared toolkit MP4 assets",len(out))
    return out

def get_loc():
    """Library of Congress API; only accept direct MP4 assets with explicit reuse rights."""
    out=[]; seen=set()
    for q in ("United States history film","NASA space history film","American natural history film"):
        try:
            j=requests.get("https://www.loc.gov/film-and-videos/",
                params={"q":q,"fo":"json","c":30},headers={"User-Agent":UA},timeout=25).json()
            for result in j.get("results",[]):
                item_url=result.get("id") or result.get("url") or ""
                if not item_url.startswith("https://www.loc.gov/"): continue
                detail=requests.get(item_url.rstrip("/")+"/",params={"fo":"json"},
                    headers={"User-Agent":UA},timeout=25).json()
                url=_direct_mp4(detail)
                item=detail.get("item") or {}
                title=clean(item.get("title") or result.get("title"))
                rights=clean(item.get("rights") or item.get("rights_information") or item.get("access_restricted"))
                if not title or not url or url in seen: continue
                if not re.search(r"public domain|no known restrictions|cc0|creative commons.*(by|zero)",rights,re.I): continue
                seen.add(url)
                out.append({"source":"Library of Congress","id":url,"title":title,
                    "description":clean(item.get("description") or title)[:4000],
                    "url":item_url,"direct_url":url,"date":clean(item.get("date")),
                    "credit":"Library of Congress","rights_note":rights})
        except Exception as e: log("LOC search:",type(e).__name__,str(e)[:140])
    return out

def get_internet_archive():
    """Search public Internet Archive records; use only clearly licensed MP4 assets."""
    out=[]; seen=set()
    queries=(
        'mediatype:movies AND (title:"United States" OR subject:"United States")',
        'mediatype:movies AND (title:NASA OR subject:space)',
        'mediatype:movies AND (title:history OR subject:history)',
    )
    allowed_license=re.compile(r"(creativecommons\.org/licenses/(by|by-sa)/|creativecommons\.org/publicdomain/zero/|creativecommons\.org/publicdomain/mark/)",re.I)
    blocked=re.compile(r"(by-nc|by-nd|non.?commercial|no.?derivatives|all rights reserved|copyrighted|permission required)",re.I)
    for query in queries:
        try:
            search=requests.get("https://archive.org/advancedsearch.php",
                params={"q":query,"fl[]":["identifier","title","description","creator","date","licenseurl","mediatype","rights"],
                        "rows":30,"page":1,"output":"json"},
                headers={"User-Agent":UA},timeout=30)
            search.raise_for_status()
            docs=(search.json().get("response") or {}).get("docs") or []
            for doc in docs:
                identifier=str(doc.get("identifier") or "").strip()
                if not identifier or identifier in seen: continue
                metadata_response=requests.get(f"https://archive.org/metadata/{identifier}",
                    headers={"User-Agent":UA},timeout=30)
                metadata_response.raise_for_status()
                meta=metadata_response.json()
                m=meta.get("metadata") or {}
                license_url=clean(m.get("licenseurl") or doc.get("licenseurl"))
                rights=clean(m.get("rights") or doc.get("rights"))
                license_blob=license_url+" "+rights
                if blocked.search(license_blob) or not (
                    re.search(r"public domain|no known restrictions",rights,re.I) or allowed_license.search(license_url)
                ):
                    continue
                files=meta.get("files") or []
                mp4s=[]
                for file in files:
                    if not isinstance(file,dict): continue
                    name=str(file.get("name") or "")
                    fmt=str(file.get("format") or "").lower()
                    size=int(file.get("size") or 0)
                    if (name.lower().endswith(".mp4") and
                        ("mpeg4" in fmt or "mpeg-4" in fmt or fmt=="unknown" or not fmt) and
                        0<size<=MAX_MB*1024*1024):
                        mp4s.append((size,name))
                if not mp4s: continue
                mp4s.sort(reverse=True)
                size,name=mp4s[0]
                title=clean(m.get("title") or doc.get("title") or identifier)
                description=clean(m.get("description") or doc.get("description") or title)
                creator=clean(m.get("creator") or doc.get("creator") or m.get("contributor") or "Internet Archive contributor")
                item_url=f"https://archive.org/details/{identifier}"
                direct=f"https://archive.org/download/{identifier}/{requests.utils.quote(name,safe='/')}"
                seen.add(identifier)
                out.append({
                    "source":"Internet Archive","id":identifier,"title":title,
                    "description":description[:4000],"url":item_url,"direct_url":direct,
                    "date":clean(m.get("date") or doc.get("date")),"credit":creator,
                    "rights_note":license_blob,"license_url":license_url,
                    "file_size":size
                })
        except Exception as e:
            log("Internet Archive search:",type(e).__name__,str(e)[:160])
    log("Internet Archive fully licensed MP4 candidates",len(out))
    return out

def video_url(item):
    if item.get("direct_url","").startswith("https://"): return item["direct_url"]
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
    if item.get("source")=="NOAA":
        fields=[item.get("rights_note",""),item.get("caption",""),item.get("title","")]
    else:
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
    if item.get("source")=="NASA":
        rights=item.get("rights_note","")
        if (not item.get("center") or
                not item.get("url","").startswith("https://images.nasa.gov/details/") or
                (rights and not re.search(r"public domain|no known restrictions",rights,re.I))):
            log("NASA","rights gate: missing NASA asset identity/center or explicit restriction; skipped")
            return False
    if item.get("source")=="NOAA":
        if (not item.get("credit") or not item.get("direct_url","").startswith("https://oceanexplorer.noaa.gov/") or
                not re.search(r"public domain",item.get("rights_note",""),re.I) or
                re.search(r"copyright|all rights reserved|permission required|used with permission|third.party copyright",item.get("caption",""),re.I)):
            log("NOAA","rights gate: official-domain video, NOAA public-domain policy and clean caption/credit required")
            return False
    if item.get("source")=="CDC":
        if not item.get("credit") or not re.search(r"public domain",item.get("rights_note",""),re.I):
            log("CDC","rights gate: explicit public-domain statement and CDC credit required")
            return False
    if item.get("source")=="USGS":
        rights=item.get("rights_note","")
        if (not item.get("credit") or not re.search(r"public domain|united states government work|u.?s.? government work",rights,re.I)
                or not item.get("direct_url","").startswith("https://")):
            log("USGS","rights gate: direct official MP4, credit and explicit public-domain rights required")
            return False
    if item.get("source")=="NARA":
        rights=item.get("rights_note","")
        if (not item.get("credit") or not re.search(r"public domain|no known restrictions|unrestricted",rights,re.I)
                or not item.get("direct_url","").startswith("https://")):
            log("NARA","rights gate: record-level unrestricted/public-domain rights and credit required")
            return False
    if item.get("source")=="EPA":
        rights=item.get("rights_note","")
        if (not item.get("credit") or not re.search(r"public domain|u.?s.? government work|united states government work",rights,re.I)
                or not item.get("url","").startswith("https://www.dvidshub.net/")):
            log("EPA","rights gate: official EPA-origin DVIDS asset with explicit government-use rights required")
            return False
    if item.get("source")=="NSF":
        rights=item.get("rights_note","")
        if (not item.get("credit") or not re.search(r"public domain|creative commons|cc0",rights,re.I)
                or not item.get("direct_url","").startswith("https://")):
            log("NSF","rights gate: explicit asset-level public-domain or reuse permission required")
            return False
    if item.get("source")=="DVIDS":
        rights=item.get("rights_note","")
        if not item.get("credit"):
            log("DVIDS","rights gate: missing attribution; skipped")
            return False
        if not re.search(r"public domain|u\.?s\.? government work|united states government work|no known restrictions|government-produced",rights,re.I):
            log("DVIDS","rights gate: no explicit asset-level public-domain/government-use clearance; skipped")
            return False
    if item.get("source")=="NPS":
        rights=item.get("rights_note","")
        basis=item.get("rights_basis","")
        direct=item.get("direct_url","")
        nps_host=(direct.startswith("https://www.nps.gov/nps-audiovideo/") or
                  direct.startswith("https://nps.gov/nps-audiovideo/"))
        explicit=bool(re.search(r"public domain|cc0|creative commons.*(by|zero)",rights,re.I) and
                      re.search(r"\\bfull\\b",item.get("granting_rights",""),re.I))
        nps_credit=bool(re.search(r"\\bNPS\\b|National Park Service",item.get("credit",""),re.I))
        blocked=bool(re.search(r"used with permission|permission must be secured|permission required|all rights reserved|third.party copyright|copyrighted|not for commercial use|no commercial use|©",rights,re.I))
        if not (nps_host and item.get("credit") and
                (explicit or (basis.startswith("NPS-produced credit") and nps_credit)) and not blocked):
            log("NPS","rights gate: official NPS MP4, attribution, qualifying rights basis and no restriction required")
            return False
    if item.get("source")=="Library of Congress" and not (
        item.get("credit") and
        re.search(r"public domain|no known restrictions|cc0|creative commons.*(by|zero)",item.get("rights_note",""),re.I)):
        log(item.get("source"),"rights gate: asset-specific reuse rights and credit not verified; skipped")
        return False
    if item.get("source")=="Internet Archive":
        license_url=item.get("license_url","")
        rights=item.get("rights_note","")
        permitted=bool(re.search(r"public domain|no known restrictions",rights,re.I) or
                       re.search(r"creativecommons\.org/licenses/(by|by-sa)/|creativecommons\.org/publicdomain/(zero|mark)/",license_url,re.I))
        if (not item.get("credit") or not item.get("direct_url","").startswith("https://archive.org/download/") or
            not permitted or re.search(r"by-nc|by-nd|non.?commercial|no.?derivatives|all rights reserved|copyrighted|permission required",rights+" "+license_url,re.I)):
            log("Internet Archive","rights gate: explicit commercial-compatible license/public-domain status and creator credit required; skipped")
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

def originality_gate(title,narration,source_text=""):
    """Reject thin, repetitive, weakly grounded, or near-duplicate narration before rendering."""
    words=re.findall(r"[a-z0-9]+",(narration or "").lower())
    if len(words)<450: return False,"narration is too short"
    if len(set(words))/max(1,len(words))<0.36: return False,"low vocabulary diversity"
    sentences=[re.sub(r"[^a-z0-9 ]","",x.lower()).strip()
               for x in re.split(r"(?<=[.!?])\s+",narration) if len(x.split())>=5]
    if len(sentences)<8 or len(set(sentences))/max(1,len(sentences))<0.92:
        return False,"repeated or insufficiently developed sentences"
    paragraphs=[p.strip() for p in re.split(r"\n\s*\n",narration) if len(p.split())>=35]
    if len(paragraphs)<5: return False,"documentary must contain at least five substantive paragraphs"
    openings=[tuple(re.findall(r"[a-z0-9]+",p.lower())[:6]) for p in paragraphs]
    if len(set(openings))/max(1,len(openings))<0.9: return False,"paragraph openings are repetitive"
    source_words=set(re.findall(r"[a-z0-9]{3,}",(source_text or "").lower()))
    script_words=set(re.findall(r"[a-z0-9]{3,}",(narration or "").lower()))
    if len(source_words)<20: return False,"insufficient source detail for an evidence-led documentary"
    grounding=len(source_words & script_words)/max(1,len(script_words))
    if grounding<0.12: return False,f"weak source grounding ({grounding:.0%} source-linked terms)"
    shingles={tuple(words[i:i+5]) for i in range(max(0,len(words)-4))}
    for path in OUT.glob("*.json"):
        try:
            prior=json.loads(path.read_text(encoding="utf-8"))
            prior_words=re.findall(r"[a-z0-9]+",prior.get("narration","").lower())
            if len(prior_words)<250: continue
            prior_shingles={tuple(prior_words[i:i+5]) for i in range(max(0,len(prior_words)-4))}
            similarity=len(shingles & prior_shingles)/max(1,len(shingles | prior_shingles))
            if similarity>=0.52: return False,f"near-duplicate narration detected against {path.name} ({similarity:.2f})"
        except Exception: continue
    return True,f"originality checks passed; source grounding {grounding:.0%}; {len(paragraphs)} substantive paragraphs"


def align_footage_to_narration(clips,assets,narration):
    """Order real, rights-cleared footage by the narration paragraph it best illustrates."""
    if not clips or not assets or len(clips)!=len(assets):
        return clips
    stop={"the","and","for","with","from","that","this","into","over","after","before",
          "they","them","their","there","where","when","what","which","about","have",
          "has","had","will","would","could","should","been","being","also","than",
          "then","while","were","was","are","but","not","its","our","you","your"}
    def words(value):
        return {w for w in re.findall(r"[a-z0-9]{3,}",str(value or "").lower()) if w not in stop}
    paragraphs=[p.strip() for p in re.split(r"\n\s*\n",narration) if len(p.split())>=12]
    if not paragraphs:
        paragraphs=[narration]
    asset_terms=[]
    for asset in assets:
        asset_terms.append(words(asset.get("title","")+" "+asset.get("description","")[:1800]))
    # For each asset, find the earliest paragraph it is most relevant to.
    ranked=[]
    for index,terms_set in enumerate(asset_terms):
        best_position=len(paragraphs)
        best_score=0.0
        for p_index,paragraph in enumerate(paragraphs):
            p_terms=words(paragraph)
            score=len(terms_set & p_terms)/max(1,min(len(terms_set),len(p_terms)))
            if score>best_score:
                best_score=score
                best_position=p_index
        ranked.append((best_position,-best_score,index))
    order=[x[2] for x in sorted(ranked)]
    log("Narration-to-footage alignment order",[
        {"asset":assets[i].get("title","")[:90],"paragraph_index":ranked[i][0]}
        for i in order
    ])
    return [clips[i] for i in order]


def render(source,item,clips,narration):
    """Render a narrated long-form video with burned-in captions; fail closed if voiceover fails."""
    # Every deliverable is named from its actual subject, with source prefix to avoid collisions.
    slug=re.sub(r"[^a-z0-9]+","-",item["title"].lower()).strip("-")[:65].strip("-") or "documentary"
    subject_slug=f"{source.lower()}-{slug}"
    audio=OUT/f"{subject_slug}.mp3"; final=OUT/f"{subject_slug}.mp4"
    parts=[]; total=0.0
    for i,clip in enumerate(clips):
        seconds=duration(clip)
        if seconds<=0: continue
        part=OUT/f"{subject_slug}-footage-part-{i+1}.mp4"
        # Preserve authentic source footage. Avoid synthetic camera movement,
        # aggressive color grading, fake depth, or AI-like visual effects.
        # Only standardize delivery format and apply a restrained natural finish.
        visual_filter=(
            "scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,fps=25,setsar=1,"
            "eq=contrast=1.02:saturation=1.03:brightness=0,"
            "unsharp=5:5:0.12:3:3:0.04"
        )
        subprocess.run(["ffmpeg","-y","-i",str(clip),"-vf",visual_filter,"-an","-c:v","libx264","-preset","veryfast","-crf","22","-pix_fmt","yuv420p",str(part)],check=True,capture_output=True,timeout=900)
        parts.append(part); total+=seconds
    if not parts or total<=0: raise RuntimeError("No valid footage duration available.")
    concat=OUT/f"{subject_slug}-concat.txt"
    concat.write_text("\n".join("file '"+p.resolve().as_posix()+"'" for p in parts)+"\n",encoding="utf-8")
    base=["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat)]
    if not narration or len(narration.split()) < 450:
        raise RuntimeError("A 450+ word source-grounded narration is mandatory for long-form publication.")
    voice(narration,audio)
    if not audio.exists() or audio.stat().st_size<1000:
        raise RuntimeError("Mandatory long-form voiceover file missing or too small.")
    render_duration=duration(audio)
    if render_duration<=0:
        raise RuntimeError("Could not measure mandatory long-form narration duration.")
    if total < render_duration*1.05:
        raise RuntimeError(f"Insufficient unique footage ({total:.1f}s) for narration ({render_duration:.1f}s); refusing to loop/recycle visuals.")
    captions=OUT/f"{source}_{slug}.srt"
    sentences=[x.strip() for x in re.split(r"(?<=[.!?])\s+",narration) if x.strip()]
    chunks=[]; current=[]
    for sentence in sentences:
        if current and len(" ".join(current+[sentence]).split())>16:
            chunks.append(" ".join(current)); current=[sentence]
        else:
            current.append(sentence)
    if current: chunks.append(" ".join(current))
    weights=[max(1,len(x.split())) for x in chunks]; total_words=sum(weights); cursor=0.0
    def stamp(value):
        ms=max(0,int(value*1000)); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); sec,ms=divmod(ms,1000)
        return f"{h:02}:{m:02}:{sec:02},{ms:03}"
    blocks=[]
    for i,(chunk,weight) in enumerate(zip(chunks,weights),1):
        end=render_duration if i==len(chunks) else cursor+render_duration*weight/total_words
        blocks.append(f"{i}\n{stamp(cursor)} --> {stamp(end)}\n{chunk}\n")
        cursor=end
    captions.write_text("\n".join(blocks),encoding="utf-8")
    subtitle_filter="subtitles="+captions.resolve().as_posix()
    subprocess.run(base+["-i",str(audio),"-map","0:v:0","-map","1:a:0","-vf",subtitle_filter,"-t",str(render_duration),"-c:v","libx264","-preset","veryfast","-crf","22","-pix_fmt","yuv420p","-c:a","aac","-b:a","160k","-movflags","+faststart",str(final)],check=True,capture_output=True,timeout=900)
    if not final.exists() or final.stat().st_size<100000: raise RuntimeError("Rendered video missing or too small.")
    return final

def make_thumbnail(clip_path,item,output_path):
    """Create a high-contrast 1280x720 YouTube thumbnail from approved source footage."""
    from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
    frame=OUT/(output_path.stem+"_thumb_frame.jpg")
    subprocess.run(["ffmpeg","-y","-ss","1","-i",str(clip_path),"-frames:v","1","-q:v","2",str(frame)],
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
    accent=(40,190,255,255) if source in ("NASA","NOAA","USGS") else (255,178,55,255)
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
def analytics_topic_scores():
    try:
        data=json.loads((OUT/"analytics_feedback.json").read_text(encoding="utf-8"))
        return {str(x.get("category")):float(x.get("score") or 0) for x in data.get("topic_performance",[])}
    except Exception:
        return {}

def live_discovery_snapshot():
    """Read discovery metadata only; never download, record, or republish a live stream."""
    try:
        data=json.loads(Path("output_videos/official_live_sources.json").read_text(encoding="utf-8"))
        return {
            "checked_at_utc":data.get("checked_at_utc"),
            "live_video_count":data.get("live_video_count",0),
            "upcoming_video_count":data.get("upcoming_video_count",0),
            "sources":[{"provider":x.get("provider"),"status":x.get("status"),"url":x.get("url"),
                        "live_items":[{"title":v.get("title"),"url":v.get("url"),"live_status":v.get("live_status")}
                                      for v in x.get("live_items",[])]} for x in data.get("sources",[])],
            "reuse_policy":"Discovery metadata only. Live streams are never downloaded or reused; archived footage requires asset-level rights clearance."
        }
    except Exception:
        return {"available":False,"reuse_policy":"No live discovery report found; only independently rights-cleared published assets may be used."}

def create(source,items,offset):
    candidates=[x for x in items if x["source"]==source and len(x["description"].split())>25]
    # Screen every provider's item-level rights before choosing a lead story.
    # This prevents restricted metadata from entering narration or footage selection.
    candidates=[x for x in candidates if rights_check(x)]
    log(source,"candidates after asset-level rights screening",len(candidates))
    # Prefer interview-style material when available, then use publication date.
    # This feeds both the long-form documentary and its derived Shorts.
    interview_terms=("interview","press conference","press briefing","media briefing",
        "media availability","q&a","question and answer","testimony","hearing",
        "remarks","roundtable","fireside chat","news conference","official briefing")
    def interview_score(asset):
        text_blob=(asset.get("title","")+" "+asset.get("description","")).lower()
        return sum(1 for term in interview_terms if term in text_blob)
    candidates.sort(key=lambda x:(interview_score(x),x.get("date","")),reverse=True)
    if not candidates: log(source,"no factual source item"); return None
    log(source,"interview-style candidates",sum(1 for x in candidates if interview_score(x)>0))
    scores=analytics_topic_scores()
    if scores:
        from growth_quality import classify_topic
        candidates.sort(key=lambda x:(scores.get(classify_topic(x.get("title",""),x.get("description",""))[0],0),
                                      x.get("date","")),reverse=True)
        log(source,"candidate ranking uses own-channel Analytics topic scores")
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
    supporting_material="\n".join(
        f"RELATED OFFICIAL ASSET {i+1}: {c.get('title','')} | DATE: {c.get('date','')} | URL: {c.get('url','')} | DETAILS: {c.get('description','')[:900]}"
        for i,c in enumerate(candidates[:6]))
    prompt=f"""Create a distinctive 650-850 word English documentary for Digital Orbit, grounded ONLY in these official source records. This must feel like a carefully researched editorial documentary, not a generic automated news summary. First identify the most interesting factual question or insight that these records genuinely support. Choose the best-fitting structure for THIS story (such as a timeline, technical explainer, field report, institutional decision analysis, mission/science deep dive, or confirmed-facts-versus-unknowns investigation); do not force every video into the same structure. Build a clear beginning, evidence-led middle, and meaningful conclusion. Use specific details from the supplied records, explain why they matter, distinguish confirmed facts from uncertainty, and connect related assets only where the connection is supported. Write 5-8 substantive paragraphs with varied sentence rhythm. Do not use boilerplate openings, repeated section phrases, generic calls to action, padding, or repeat the same point in different words. Never invent facts, quotes, dates, numbers, mission status, motives, or consequences. Clearly identify archival footage as archival. If the records cannot support a genuinely useful 450+ word story without repetition or speculation, return exactly SKIP_STORY. LEAD TITLE: {item['title']} LEAD SOURCE: {item.get('url','')} LEAD DETAILS: {item['description'][:3500]} RELATED OFFICIAL RECORDS:\\n{supporting_material}"""
    narration=gemini(prompt)
    if not narration or len(narration.split()) < 450 or len(narration.split()) > 1000:
        log(source,"skipped: no sufficiently detailed source-grounded long-form narration")
        return None
    source_material="\n".join([item.get("title",""),item.get("description",""),supporting_material])
    original,original_reason=originality_gate(item["title"],narration,source_material)
    if not original:
        log(source,"ORIGINALITY GATE FAILED:",original_reason)
        return None
    log(source,"ORIGINALITY GATE PASS:",original_reason)
    clips=[]; used=[]; used_asset_ids=set()
    for n,c in enumerate(candidates[:8]):
        try:
            asset_id=str(c.get("id") or c.get("direct_url") or c.get("url") or "")
            if not asset_id or asset_id in used_asset_ids:
                continue
            p=OUT/f"{source.lower()}_clip_{offset}_{len(clips)}.mp4"
            if fetch_clip(c,p) and duration(p)>0:
                clips.append(p); used.append(c); used_asset_ids.add(asset_id)
            if len(clips)>=4: break
        except Exception as e:
            log(source,"clip rejected",type(e).__name__,str(e)[:120])
            log(source,"clip rejection traceback:",traceback.format_exc()[-5000:])
    if len(clips)<3:
        log(source,"skipped: at least 3 distinct rights-cleared footage assets are required; found",len(clips))
        return None
    # Sequence official footage in the order its subject matter appears in the narration.\n    clips=align_footage_to_narration(clips,used,narration)\n    video=render(source,item,clips,narration)
    thumbnail=make_thumbnail(clips[0],item,video.with_suffix(".jpg"))
    sources=[{"title":x["title"],"url":x.get("url",""),"credit":x.get("credit","")} for x in used]
    # Build factual, topic-specific SEO metadata before any upload.
    title=item["title"].strip()[:95]
    source_terms=list(dict.fromkeys(re.findall(r"[A-Za-z0-9]{3,}",title.lower())))
    # tags are assembled below from the title and official source description.
    credits="\n".join(f"- {x['title']} | {x['url']} | {x['credit']}" for x in sources)
    source_detail=clean(item.get("description",""))
    narration_detail=clean(narration) if narration else ""
    topic_detail=(narration_detail or source_detail)[:1100]
    keyword_words=list(dict.fromkeys(re.findall(r"[A-Za-z0-9]{3,}",(title+" "+source_detail[:1200]).lower())))
    keyword_phrases=[]
    title_words=re.findall(r"[A-Za-z0-9]{2,}",title)
    for width in (2,3):
        for start in range(max(0,len(title_words)-width+1)):
            phrase=" ".join(title_words[start:start+width])
            if len(phrase)>=7 and phrase.lower() not in [x.lower() for x in keyword_phrases]:
                keyword_phrases.append(phrase)
            if len(keyword_phrases)>=6: break
        if len(keyword_phrases)>=6: break
    source_tags={"NOAA":["NOAA Ocean Exploration","underwater exploration","deep sea science","ocean discovery"],
                 "DVIDS":["U.S. military footage","Department of Defense","official military briefing"]}
    tags=list(dict.fromkeys(["Digital Orbit",source,"official "+source+" footage",
        "science and technology","documentary explainer","space and science"]+
        source_tags.get(source,[])+keyword_phrases+keyword_words[:10]))[:20]
    desc=(f"{title}\n\n"
          f"What is happening, what the official source confirms, and the context behind this story. "
          f"Digital Orbit brings together relevant {source} material to help viewers understand "
          f"the subject clearly, with source details and footage credits included below.\n\n"
          f"IN THIS VIDEO\n{topic_detail}\n\n"
          f"WHY WATCH\nA focused, source-based explainer with relevant footage, clear context, "
          f"and no unsupported claims.\n\n"
          f"OFFICIAL SOURCE / FURTHER READING\n{item.get('url','')}\n\n"
          f"FOOTAGE SOURCES AND CREDITS\n{credits}\n\n"
          f"Subscribe to Digital Orbit for more carefully sourced documentaries and explainers.\n\n"
          f"#DigitalOrbit #{source} #Explained #Documentary #Science")
    # Mandatory YouTube policy/metadata gate before long-form upload.
    from youtube_policy_gate import validate_news_upload
    policy_ok, policy_reasons = validate_news_upload(
        title, desc, tags, item.get("url", ""), narration,
        is_shorts=False, contains_synthetic_media=False
    )
    if not policy_ok:
        raise RuntimeError("YOUTUBE POLICY GATE FAILED: " + "; ".join(policy_reasons))
    log("YOUTUBE POLICY GATE PASS: long-form source, narration and metadata checks passed")
    if not (20 <= len(title) <= 100 and len(desc) >= 200 and len(tags) >= 5 and "#DigitalOrbit" in desc):
        raise RuntimeError("SEO GATE FAILED: title/description/tags/hashtags incomplete; upload blocked.")
    log("LONG-FORM SEO GATE PASS",json.dumps({"title_chars":len(title),"description_chars":len(desc),"tags":len(tags)}))
    category=__import__("growth_quality").classify_topic(title,source_detail)[0]
    (video.with_suffix(".json")).write_text(json.dumps({
        "source":source,"title":title,"description":desc,"tags":tags,"seo_gate":"PASS",
        "assets":sources,"narration":narration,"originality_gate":"PASS",
        "originality_notes":{"word_count":len(narration.split()),"distinct_rights_cleared_assets":len(used),"no_visual_looping":True},
        "live_discovery_context":live_discovery_snapshot(),
        "analytics_topic_score":scores.get(category,0)
    },indent=2))
    if os.getenv("LONGFORM_UPLOAD_ENABLED","false").lower()=="true":
        from youtube_upload import upload_long_video
        log("Upload result",upload_long_video(video,title,desc,item.get("url",""),"28" if source in ("NASA","NOAA") else "25",offset,thumbnail,tags))
    log(source,"rendered",video); return str(video)
def main():
    for x in ("ffmpeg","ffprobe"): subprocess.run([x,"-version"],check=True,capture_output=True)
    live_context=live_discovery_snapshot()
    log("Official live discovery snapshot:",live_context.get("checked_at_utc","unavailable"),
        "| confirmed live metadata items:",live_context.get("live_video_count",0),
        "| policy: live streams are discovery-only; published assets require separate rights checks")
    # Produce one independent long-form video from each requested official source.
    # Never substitute another provider for a failed source: keep the daily report
    # explicit about which source did not pass availability, rights, footage or QC.
    source_sets=[
        ("NASA",get_nasa()),
        ("NPS",get_nps()),
        ("DVIDS",get_dvids()),
        ("NOAA",get_noaa()),
        ("Library of Congress",get_loc()),
        ("USGS",get_usgs()),
        ("NARA",get_nara()),
        ("EPA",get_epa()),
        ("NSF",get_nsf()),
    ]
    source_sets=[(name,items) for name,items in source_sets if is_approved_video_source(name)]
    log("Daily required source order:",[name for name,_ in source_sets])
    # One output per source; the workflow sets this to three.
    try:
        daily_target = max(1, min(3, int(os.getenv("LONGFORM_DAILY_TARGET", "3"))))
    except (TypeError, ValueError):
        daily_target = 3
    results=[]
    attempted_sources=[]
    source_diagnostics={}
    for source_name,source_items in source_sets:
        descriptive=[item for item in source_items if len(item.get("description","").split())>25]
        approved=[item for item in descriptive if rights_check(item)]
        source_diagnostics[source_name]={
            "discovered":len(source_items),
            "with_sufficient_description":len(descriptive),
            "rights_approved":len(approved),
            "attempted":False,
            "produced":False
        }
        log(source_name,"source diagnostics",json.dumps(source_diagnostics[source_name]))
    for i,(s,items) in enumerate(source_sets):
        if len(results) >= daily_target:
            log("Daily long-form target reached; remaining sources are fallback-only and will not be processed.")
            break
        attempted_sources.append(s)
        source_diagnostics[s]["attempted"]=True
        try:
            x=create(s,items,len(results)*15)
            if x:
                results.append(x)
                source_diagnostics[s]["produced"]=True
                source_diagnostics[s]["output"]=x
            else:
                log(s,"no approved long-form asset; continuing to next provider")
        except Exception as e:
            source_diagnostics[s]["error"]=type(e).__name__+": "+str(e)[:180]
            log(s,"pipeline safely failed; continuing to next provider",type(e).__name__,str(e)[:220])
    report={
        "date_utc":datetime.now(timezone.utc).isoformat(),
        "videos":results,
        "video_count":len(results),
        "daily_target":daily_target,
        "attempted_sources":attempted_sources,
        "source_diagnostics":source_diagnostics,
        "target":"Up to three long-form videos per daily run: one each from NPS, DVIDS and NASA. Each source is independently rights-screened; a source that fails availability, rights, footage, narration, QC or SEO is skipped rather than replaced by another provider."
    }
    (OUT/"daily_report.json").write_text(json.dumps(report,indent=2))
    log("Finished:",len(results),"of",daily_target,"target videos. No source is forced through rights or SEO gates.")
    if len(results) < daily_target:
        missing=[name for name in ("NPS","DVIDS","NASA") if not source_diagnostics.get(name,{}).get("produced")]
        raise SystemExit(
            f"LONG-FORM DAILY TARGET NOT MET: produced {len(results)}/{daily_target}; "
            f"missing sources: {', '.join(missing) or 'unknown'}. "
            "See daily_report.json and provider diagnostics; workflow must not report a successful production run."
        )
if __name__=="__main__": main()

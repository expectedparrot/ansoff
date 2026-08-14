from __future__ import annotations

import time
from datetime import date

import httpx

from ansoff.models import Source
from ansoff.store import Store
from .fetch import capture


class EdgarClient:
    def __init__(self, user_agent: str, client=None, sleep=time.sleep, clock=time.monotonic):
        self.client = client or httpx.Client(timeout=30, headers={"User-Agent": user_agent})
        self.sleep, self.clock, self.last = sleep, clock, None

    def get(self, url: str):
        if self.last is not None:
            delay = .125 - (self.clock() - self.last)
            if delay > 0: self.sleep(delay)
        for attempt in range(5):
            response = self.client.get(url)
            self.last = self.clock()
            if response.status_code not in {403, 429}: response.raise_for_status(); return response
            self.sleep(min(2 ** attempt, 16))
        response.raise_for_status()


def fetch_filings(store: Store, ticker: str, forms: set[str], since: date, limit: int, client=None):
    user_agent = store.project().get("edgar", {}).get("user_agent")
    if not user_agent: raise ValueError("edgar.user_agent is required in .ansoff/project.json (name + contact email)")
    api = EdgarClient(user_agent, client=client)
    tickers = api.get("https://www.sec.gov/files/company_tickers.json").json()
    row = next((x for x in tickers.values() if x["ticker"].upper() == ticker.upper()), None)
    if not row: raise ValueError(f"unknown SEC ticker {ticker}")
    cik = int(row["cik_str"]); submissions = api.get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json(); recent=submissions["filings"]["recent"]
    source_name=f"{ticker.upper()} SEC filings";sources=store.load("sources"); source=next((s for s in sources.values() if s.type=="filing" and s.name==source_name),None)
    if source is None:
        sid=store.next_id("S");source=Source(id=sid,name=source_name,type="filing",reliability="B");sources[sid]=source
    captured=[]
    for accession,form,filed,primary in zip(recent["accessionNumber"],recent["form"],recent["filingDate"],recent["primaryDocument"]):
        if len(captured)>=limit:break
        if form not in forms or date.fromisoformat(filed)<since:continue
        accession_plain=accession.replace("-","");url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession_plain}/{primary}"
        response=api.get(url);media=response.headers.get("content-type","text/html").split(";")[0];digest,_=capture(store,response.content,method="edgar",url=url,title=f"{ticker.upper()} {form} {filed}",media_type=media,tags=["edgar",form,ticker.upper()],source=None)
        if digest not in source.docs:source.docs.append(digest)
        captured.append({"doc":digest,"form":form,"filed":filed,"url":url})
    sources[source.id]=source;store.save("sources",sources)
    return source.id,captured

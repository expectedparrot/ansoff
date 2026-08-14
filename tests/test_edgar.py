from ansoff.collect.edgar import fetch_filings
from ansoff.store import Store


class Response:
    def __init__(self, payload=None, content=b"", headers=None): self.payload=payload;self.content=content;self.headers=headers or {};self.status_code=200
    def json(self): return self.payload
    def raise_for_status(self): pass


class Client:
    def __init__(self): self.urls=[]
    def get(self,url):
        self.urls.append(url)
        if url.endswith("company_tickers.json"):return Response({"0":{"ticker":"ACME","cik_str":42}})
        if "submissions" in url:return Response({"filings":{"recent":{"accessionNumber":["0000042-26-000001"],"form":["10-K"],"filingDate":["2026-02-01"],"primaryDocument":["annual.htm"]}}})
        return Response(content=b"<html><body>Annual filing</body></html>",headers={"content-type":"text/html"})


def test_edgar_resolution_and_capture(tmp_path):
    store=Store(tmp_path);store.init("Demo");project=store.project();project["edgar"]["user_agent"]="Researcher test@example.com";store.write_json(store.base/"project.json",project)
    client=Client();source,items=fetch_filings(store,"ACME",{"10-K"},__import__("datetime").date(2025,1,1),10,client=client)
    assert source=="S1" and len(items)==1
    assert store.document(items[0]["doc"])["fetch_method"]=="edgar"
    assert client.urls[1].endswith("CIK0000000042.json")

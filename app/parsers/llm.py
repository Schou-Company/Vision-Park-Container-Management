"""Optional fallback: ask an OpenAI-compatible chat endpoint to extract the fields from the PDF *text*.

Works with OpenAI, Ollama (`http://host:11434/v1`), vLLM, LM Studio, Azure OpenAI v1, ...
Only used when no template parser could read the document completely.
"""
import json
import logging
import re

import httpx

from ..config import get_settings
from .normalize import ParsedOrder, ParseResult, dmy, iso6346_ok, norm_container, norm_order, upper

log = logging.getLogger(__name__)

# Same rules as the Logic App prompt, adapted to text input.
PROMPT = """You are a highly accurate data extractor for shipping documents (transport receipts, freight letters).
Rules:
1. Output ALL TEXT UPPERCASE and TRIMMED.
2. Order number starts with PODK followed by 7 digits (11 characters).
3. Container number: four letters followed by seven digits, e.g. MSKU1234567. Remove spaces and dashes.
4. Note is usually a person's name, labelled "Leveringsref" or "Attn"/"Att."; "Leveringsref" wins if both exist.
5. unloadDate: the unload/delivery date as YYYY-MM-DD. Danish documents print dates DAY first (DD-MM-YY).
6. forwarder: the transport company that issued the document (e.g. ANCOTRANS, FREDERICIA SHIPPING).
7. deliveryAddress: company name and address the goods were delivered to, comma separated.
8. If a value cannot be found use null. Never invent values.
Return ONLY a JSON array, one object per order number, with exactly these keys:
[{"orderNumber": "...", "containerNumber": "...", "note": "...", "unloadDate": "...", "forwarder": "...", "deliveryAddress": "..."}]"""


def parse(text: str) -> ParseResult:
    s = get_settings()
    if not s.llm_configured:
        return ParseResult("llm", [], False, ["LLM fallback not configured"])
    if len(text.strip()) < 40:
        return ParseResult("llm", [], False, ["PDF has no text layer (scanned?) - needs manual review"])
    headers = {"Authorization": f"Bearer {s.llm_api_key}"} if s.llm_api_key else {}
    body = {
        "model": s.llm_model,
        "temperature": 0,
        "messages": [{"role": "system", "content": PROMPT},
                     {"role": "user", "content": "Extract the data from this document text:\n\n" + text[:15000]}],
    }
    try:
        r = httpx.post(f"{s.llm_base_url.rstrip('/')}/chat/completions", json=body, headers=headers, timeout=120)
        r.raise_for_status()
        content = r.json()["choices"][0]["message"]["content"]
        content = re.sub(r"^```(?:json)?|```$", "", content.strip(), flags=re.M).strip()
        data = json.loads(content)
        if isinstance(data, dict):
            data = data.get("orders") or [data]
    except Exception as e:  # noqa: BLE001
        log.warning("LLM extraction failed: %s", e)
        return ParseResult("llm", [], False, [f"LLM extraction failed: {e}"])

    orders = []
    for d in data:
        raw_date = d.get("unloadDate")
        unload = None
        if raw_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
            from datetime import date
            try:
                unload = date.fromisoformat(raw_date)
            except ValueError:
                unload = None
        elif raw_date:
            unload = dmy(raw_date)
        c = norm_container(d.get("containerNumber"))
        po = ParsedOrder(order_number=norm_order(d.get("orderNumber")), container_number=c, note=upper(d.get("note")),
                         forwarder=upper(d.get("forwarder")), delivery_address=upper(d.get("deliveryAddress")),
                         unload_date=unload)
        if c and not iso6346_ok(c):
            po.warnings.append(f"container {c} fails the ISO 6346 check digit")
        orders.append(po)
    problems = [] if orders else ["LLM returned no orders"]
    complete = bool(orders) and all(o.valid and o.delivery_address for o in orders)
    if orders and not complete:
        problems.append("LLM result incomplete")
    return ParseResult("llm", orders, complete, problems)

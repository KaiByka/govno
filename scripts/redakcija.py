#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
redakcija.py — Urednički i novinarski engine za satirični list ŠIT (govno.si).

Funkcionalnosti:
1. Skauting (fetch_rss): Čita najnovije vijesti s hrvatskih portala (Index, Telegram, N1).
2. Prijedlog (propose): Sastavlja satirične prijedloge prema strogim stilskim pravilima lista.
3. Primjena (apply): Nakon korisničkog odobrenja ažurira index.html i script.js,
   čuvajući CRLF terminatore linija i ravnotežu rubrika.
"""

import argparse
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INDEX_HTML = BASE_DIR / "index.html"
SCRIPT_JS = BASE_DIR / "script.js"

RSS_FEEDS = {
    "index_vijesti": "https://www.index.hr/rss/vijesti",
    "telegram": "https://www.telegram.hr/feed/",
    "n1": "https://n1info.hr/feed/",
}

PROMPT_STYLE_GUIDE = """
Ti si novinar i urednik nezavisnog satiričnog lista ŠIT (govno.si).
Format i stil lista:
- Suha, apsurdna, cinična satira na aktualnosti u Hrvatskoj. Stvarne događaje i citate pomaknuti točno jedan korak dalje.
- Kicker: MAKSIMALNO satiričan — kratak, upečatljiv, provokativan (npr. 'OTPAD SANIRA OTPAD', 'VJERAN DO POSLJEDNJEG DAHA', 'SRCE NA SLUŽBENOM PUTU'). Nikada samo opisna oznaka rubrike.
- Naslov: Duži, novinarski i apsurdan.
- Dek: Točno JEDNA rečenica koja zaokružuje apsurd.
- Puni tekst: MAKSIMALNO DVA PASUSA. Koristiti kovrdžave navodnike “ ”.
- Meta: Rubrika i procjena vremena čitanja (npr. 'društvo', '2 min').
- Igra riječi govno.si / govno si u komentarima i tickeru (npr. 'Ministre, govno.si na to kaže: ...').
"""

def fetch_rss_articles(limit_per_feed=5):
    """Prikuplja najnovije naslove i sažetke iz zadanih RSS feedova."""
    articles = []
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GovnoRedakcija/1.0"}
    for source, url in RSS_FEEDS.items():
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                xml_data = resp.read()
            root = ET.fromstring(xml_data)
            # Standard RSS 2.0
            channel = root.find("channel")
            if channel is None:
                continue
            items = channel.findall("item")[:limit_per_feed]
            for item in items:
                title = item.findtext("title") or ""
                link = item.findtext("link") or ""
                desc = item.findtext("description") or ""
                # Očisti jednostavni HTML iz opisa
                desc_clean = re.sub(r"<[^>]+>", "", desc).strip()
                articles.append({
                    "source": source,
                    "title": html.unescape(title.strip()),
                    "link": link.strip(),
                    "summary": html.unescape(desc_clean[:300]),
                })
        except Exception as e:
            print(f"[UPOZORENJE] Greška pri dohvatu RSS za {source}: {e}", file=sys.stderr)
    return articles

def generate_with_gemini(api_key, articles):
    """Poziva Gemini API za generiranje satiričnog nacrta na temelju prikupljenih članaka."""
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    articles_text = "\n\n".join(
        f"- [{a['source']}] {a['title']}\n  Izvor: {a['link']}\n  Sažetak: {a['summary']}"
        for a in articles[:10]
    )

    prompt = f"""{PROMPT_STYLE_GUIDE}

Na temelju sljedećih stvarnih vijesti iz Hrvatske, odaberi najapsurdniju priču i sastavi prijedlog za novi broj lista ŠIT.
Vrati isključivo valjani JSON u ovom formatu:
{{
  "slug": "kratki-jedinstveni-identifikator-npr-gospic-otpad",
  "category": "politika" | "društvo" | "sport" | "kultura",
  "kicker": "UBITAČAN SATIRIČAN KICKER",
  "title": "Apsurdan novinarski naslov",
  "dek": "Točno jedna rečenica deka.",
  "body": [
    "Prvi pasus teksta (do 100 riječi)...",
    "Drugi pasus teksta (do 100 riječi)..."
  ],
  "meta_author": "piše: redakcija",
  "meta_time": "2 min",
  "source_url": "link na izvorni članak",
  "source_name": "Ime izvora (npr. Telegram.hr)",
  "source_quote": "Autentičan apsurdni citat iz vijesti (ako postoji)",
  "quote_author": "Tko je izgovorio citat"
}}

Stvarne vijesti:
{articles_text}
"""

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"}
    }

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.loads(resp.read().decode("utf-8"))
    
    text = result["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)

def read_crlf(file_path):
    """Čita datoteku u binarnom obliku i vraća tekst sačuvanih linija."""
    with open(file_path, "rb") as f:
        return f.read().decode("utf-8")

def write_crlf(file_path, content):
    """Piše datoteku garantirajući CRLF završetke linija."""
    # Normaliziraj prvo sve na LF, a zatim zamijeni LF s CRLF
    normalized = content.replace("\r\n", "\n").replace("\n", "\r\n")
    with open(file_path, "wb") as f:
        f.write(normalized.encode("utf-8"))

def apply_story_to_code(draft):
    """
    Objavljuje odobreni draft:
    1. index.html: kartica 01 u 'Šit dana', pomak 01->02..09, brisanje 09.
    2. index.html: nova category-feature kartica u odgovarajućoj rubrici.
    3. script.js: unos u storyData.
    Strogo poštuje CRLF i balans rubrika.
    """
    slug = draft["slug"]
    category = draft["category"]
    kicker = draft["kicker"]
    title = draft["title"]
    dek = draft["dek"]
    body = draft["body"]
    meta_author = draft.get("meta_author", "piše: redakcija")
    meta_time = draft.get("meta_time", "2 min")
    source_url = draft.get("source_url", "")
    source_name = draft.get("source_name", "")

    # 1. Ažuriranje script.js
    script_text = read_crlf(SCRIPT_JS)
    
    # Priprema unosa za storyData
    body_formatted = []
    for p in body:
        escaped_p = p.replace('"', '\\"')
        body_formatted.append(f'      "{escaped_p}",')
    
    if source_url and source_name:
        source_link = f'Izvor: <a href=\\"{source_url}\\" target=\\"_blank\\" rel=\\"noopener noreferrer\\">{source_name}</a>'
        body_formatted.append(f'      "{source_link}",')
    
    body_joined = "\n".join(body_formatted)

    story_data_entry = f"""  "{slug}": {{
    kicker: "{category.upper()} / {kicker}",
    title: "{title}",
    body: [
{body_joined}
    ],
    meta: ["{meta_author}", "{meta_time}"],
  }},"""

    # Umetni na početak storyData objekta
    story_data_marker = "const storyData = {"
    if story_data_marker not in script_text:
        raise RuntimeError("Nije pronađen const storyData u script.js!")
    
    new_script_text = script_text.replace(
        story_data_marker,
        f"{story_data_marker}\n{story_data_entry}"
    )
    write_crlf(SCRIPT_JS, new_script_text)
    print(f"✓ script.js ažuriran sa storyData['{slug}']")

    # 2. Ažuriranje index.html
    html_text = read_crlf(INDEX_HTML)

    # 2a. Ažuriranje sekcije 'Šit dana' (story-grid)
    grid_pattern = r'(<section class="story-grid homepage-only">)([\s\S]*?)(</section>)'
    grid_match = re.search(grid_pattern, html_text)
    if not grid_match:
        raise RuntimeError("Nije pronađena sekcija story-grid u index.html!")

    grid_header = grid_match.group(1)
    grid_content = grid_match.group(2)
    grid_footer = grid_match.group(3)

    # Pronađi sve article unutar grida
    article_pattern = r'<article class="grid-story story-card"[\s\S]*?</article>'
    existing_articles = re.findall(article_pattern, grid_content)

    # Sastavi novu karticu 01
    new_grid_card = f"""        <article class="grid-story story-card" data-category="{category}" data-story="{slug}" tabindex="0">
          <div class="story-number">01</div>
          <div class="story-kicker">{kicker}</div>
          <h3>{title}</h3>
          <p>{dek}</p>
          <div class="story-meta"><span>{category}</span><span>{meta_time}</span></div>
        </article>"""

    # Presloži postojeće kartice (01 postaje 02, ..., 08 postaje 09, a 09 se miče)
    reindexed_articles = [new_grid_card]
    for idx, art in enumerate(existing_articles[:8], start=2):
        # Ažuriraj story-number
        num_str = f"{idx:02d}"
        art_updated = re.sub(
            r'<div class="story-number">\d+</div>',
            f'<div class="story-number">{num_str}</div>',
            art
        )
        reindexed_articles.append(art_updated)

    new_grid_content = "\n" + "\n".join(reindexed_articles) + "\n      "
    html_text = html_text[:grid_match.start()] + grid_header + new_grid_content + grid_footer + html_text[grid_match.end():]

    # 2b. Ažuriranje rubrike (npr. društvo, politika...)
    # Pronađi odgovarajuću category-feature-group
    cat_pattern = rf'(<section class="category-only-section" data-category-section="{category}"[\s\S]*?<div class="category-feature-group">)([\s\S]*?)(</div>\s*<div class="category-side">)'
    cat_match = re.search(cat_pattern, html_text)
    if cat_match:
        cat_group_header = cat_match.group(1)
        cat_group_content = cat_match.group(2)
        cat_group_footer = cat_match.group(3)

        new_cat_card = f"""            <article class="category-feature story-card" data-category="{category}" data-story="{slug}" tabindex="0">
              <div class="story-kicker">{kicker}</div>
              <h1>{title}</h1>
              <p class="lead-dek">{dek}</p>
              <div class="story-meta"><span>{category}</span><span>{meta_time}</span></div>
            </article>"""

        # Dodaj na vrh category-feature-group
        updated_cat_content = "\n" + new_cat_card + cat_group_content
        html_text = html_text[:cat_match.start()] + cat_group_header + updated_cat_content + cat_group_footer + html_text[cat_match.end():]
        print(f"✓ Dodana vijest u rubriku '{category}'")
    else:
        print(f"[UPOZORENJE] Nije pronađena sekcija rubrike za '{category}'. Dodano samo u naslovnicu.")

    write_crlf(INDEX_HTML, html_text)
    print("✓ index.html ažuriran (očuvan CRLF i grid 'Šit dana')")

def main():
    parser = argparse.ArgumentParser(description="Redakcijski engine za ŠIT (govno.si)")
    subparsers = parser.add_subparsers(dest="command")

    # naredba: fetch
    subparsers.add_parser("fetch", help="Dohvaća najnovije vijesti s RSS feedova")

    # naredba: propose
    prop_parser = subparsers.add_parser("propose", help="Generira prijedlog za novi broj")
    prop_parser.add_argument("--api-key", default=os.environ.get("GEMINI_API_KEY"), help="Gemini API ključ")
    prop_parser.add_argument("--output", default="draft.json", help="Putanja za spremanje nacrta")

    # naredba: apply
    apply_parser = subparsers.add_parser("apply", help="Objavljuje odobreni nacrt u kod")
    apply_parser.add_argument("--draft", default="draft.json", help="Putanja do odobrenog JSON nacrta")

    args = parser.parse_args()

    if args.command == "fetch":
        articles = fetch_rss_articles()
        print(f"Prikupljeno {len(articles)} vijesti:")
        for idx, a in enumerate(articles, 1):
            print(f"{idx}. [{a['source']}] {a['title']}")

    elif args.command == "propose":
        articles = fetch_rss_articles()
        if not args.api_key:
            print("[INFO] GEMINI_API_KEY nije postavljen. Prikazujem sirove vijesti za pregled.")
            print(json.dumps(articles, ensure_ascii=False, indent=2))
            return
        draft = generate_with_gemini(args.api_key, articles)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(draft, f, ensure_ascii=False, indent=2)
        print(f"✓ Prijedlog spremljen u {args.output}:")
        print(json.dumps(draft, ensure_ascii=False, indent=2))

    elif args.command == "apply":
        with open(args.draft, "r", encoding="utf-8") as f:
            draft = json.load(f)
        apply_story_to_code(draft)

    else:
        parser.print_help()

if __name__ == "__main__":
    main()

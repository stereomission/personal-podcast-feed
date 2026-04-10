#!/usr/bin/env python3
"""
add_episode.py — Descarga audio de una URL y lo agrega al podcast RSS

Uso:
  python3 add_episode.py <URL> [--title "Título opcional"]

Requiere:
  pip install yt-dlp requests
  GITHUB_TOKEN en ~/.hermes/secrets/github_token

Flujo:
  1. Descarga el audio como MP3 con yt-dlp
  2. Sube el MP3 a GitHub Releases
  3. Actualiza feed.xml con el nuevo episodio
  4. Hace commit/push a GitHub Pages
"""

import sys
import os
import json
import re
import subprocess
import tempfile
import hashlib
import requests
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

# ── Config ────────────────────────────────────────────────────────────────────
GITHUB_USER  = "stereomission"
GITHUB_REPO  = "personal-podcast-feed"
GITHUB_PAGES = f"https://{GITHUB_USER}.github.io/{GITHUB_REPO}"
REPO_DIR     = Path(__file__).parent
FEED_FILE    = REPO_DIR / "feed.xml"
TOKEN_FILE   = Path.home() / ".hermes/secrets/github_token"

def get_token():
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    return os.environ.get("GITHUB_TOKEN", "")

def download_audio(url: str, outdir: str) -> tuple[str, dict]:
    """Descarga audio con yt-dlp, retorna (path_mp3, metadata)"""
    print(f"⬇️  Descargando: {url}")
    
    info_cmd = ["yt-dlp", "--dump-json", "--no-playlist", url]
    info_raw = subprocess.check_output(info_cmd, text=True)
    info = json.loads(info_raw)
    
    title    = info.get("title", "Sin título")
    uploader = info.get("uploader", info.get("channel", "Desconocido"))
    duration = info.get("duration", 0)
    thumb    = info.get("thumbnail", "")
    
    # Nombre seguro para el archivo
    safe_title = re.sub(r'[^\w\-]', '_', title)[:60]
    outpath    = os.path.join(outdir, f"{safe_title}.mp3")
    
    dl_cmd = [
        "yt-dlp",
        "--extract-audio",
        "--audio-format", "mp3",
        "--audio-quality", "128K",
        "--output", outpath,
        "--no-playlist",
        url
    ]
    subprocess.check_call(dl_cmd)
    
    return outpath, {
        "title":    title,
        "author":   uploader,
        "duration": duration,
        "thumb":    thumb,
        "url":      url,
    }

def get_or_create_release(token: str) -> str:
    """Obtiene o crea el Release 'audio-library' en GitHub, retorna upload_url"""
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    api = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}"
    
    # Buscar release existente
    resp = requests.get(f"{api}/releases", headers=headers)
    releases = resp.json()
    for r in releases:
        if r.get("tag_name") == "audio-library":
            return r["upload_url"].replace("{?name,label}", "")
    
    # Crear release
    payload = {
        "tag_name":   "audio-library",
        "name":       "Audio Library",
        "body":       "Episodios del podcast personal",
        "prerelease": False
    }
    resp = requests.post(f"{api}/releases", headers=headers, json=payload)
    r = resp.json()
    return r["upload_url"].replace("{?name,label}", "")

def upload_mp3(token: str, upload_url: str, mp3_path: str) -> str:
    """Sube el MP3 al release, retorna la URL de descarga"""
    filename = os.path.basename(mp3_path)
    headers = {
        "Authorization": f"token {token}",
        "Content-Type": "audio/mpeg"
    }
    
    # Verificar si ya existe (re-run seguro)
    api = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}"
    resp = requests.get(
        f"{api}/releases/tags/audio-library",
        headers={"Authorization": f"token {token}"}
    )
    release = resp.json()
    for asset in release.get("assets", []):
        if asset["name"] == filename:
            print(f"⚡ Ya existe en release: {filename}")
            return asset["browser_download_url"]
    
    print(f"⬆️  Subiendo {filename} a GitHub Releases...")
    with open(mp3_path, "rb") as f:
        resp = requests.post(
            f"{upload_url}?name={filename}",
            headers=headers,
            data=f
        )
    asset = resp.json()
    url = asset.get("browser_download_url", "")
    print(f"✅ Subido: {url}")
    return url

def duration_to_str(seconds: int) -> str:
    if not seconds:
        return "00:00:00"
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"

def get_file_size(path: str) -> int:
    return os.path.getsize(path)

def update_feed(mp3_url: str, mp3_path: str, meta: dict, custom_title: str = None):
    """Agrega el episodio al feed.xml"""
    ET.register_namespace("itunes", "http://www.itunes.com/dtds/podcast-1.0.dtd")
    ET.register_namespace("content", "http://purl.org/rss/1.0/modules/content/")
    
    tree = ET.parse(FEED_FILE)
    root = tree.getroot()
    channel = root.find("channel")
    
    title    = custom_title or meta["title"]
    pub_date = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    duration = duration_to_str(meta["duration"])
    size     = get_file_size(mp3_path)
    
    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = title
    ET.SubElement(item, "description").text = f"Fuente: {meta['url']}\nCanal: {meta['author']}"
    ET.SubElement(item, "pubDate").text = pub_date
    ET.SubElement(item, "guid").text = mp3_url
    
    enclosure = ET.SubElement(item, "enclosure")
    enclosure.set("url", mp3_url)
    enclosure.set("type", "audio/mpeg")
    enclosure.set("length", str(size))
    
    itunes_ns = "http://www.itunes.com/dtds/podcast-1.0.dtd"
    ET.SubElement(item, f"{{{itunes_ns}}}title").text = title
    ET.SubElement(item, f"{{{itunes_ns}}}author").text = meta["author"]
    ET.SubElement(item, f"{{{itunes_ns}}}duration").text = duration
    if meta.get("thumb"):
        img = ET.SubElement(item, f"{{{itunes_ns}}}image")
        img.set("href", meta["thumb"])
    
    tree.write(FEED_FILE, encoding="utf-8", xml_declaration=True)
    print(f"📝 Feed actualizado: {title}")

def push_feed(title: str):
    """Commit y push del feed actualizado"""
    os.chdir(REPO_DIR)
    token = get_token()
    
    # Asegurar remote con token
    subprocess.run([
        "git", "remote", "set-url", "origin",
        f"https://stereomission:{token}@github.com/{GITHUB_USER}/{GITHUB_REPO}.git"
    ], check=True)
    
    subprocess.run(["git", "config", "user.email", "martin@hermes"], check=True)
    subprocess.run(["git", "config", "user.name", "Martin"], check=True)
    subprocess.run(["git", "add", "feed.xml"], check=True)
    subprocess.run(["git", "commit", "-m", f"Add episode: {title[:60]}"], check=True)
    subprocess.run(["git", "push", "origin", "main"], check=True)
    print(f"🚀 Feed publicado en {GITHUB_PAGES}/feed.xml")

def main():
    if len(sys.argv) < 2:
        print("Uso: python3 add_episode.py <URL> [--title 'Título']")
        sys.exit(1)
    
    url          = sys.argv[1]
    custom_title = None
    if "--title" in sys.argv:
        idx = sys.argv.index("--title")
        if idx + 1 < len(sys.argv):
            custom_title = sys.argv[idx + 1]
    
    token = get_token()
    if not token:
        print("❌ No se encontró GITHUB_TOKEN. Guardalo en ~/.hermes/secrets/github_token")
        sys.exit(1)
    
    with tempfile.TemporaryDirectory() as tmpdir:
        mp3_path, meta = download_audio(url, tmpdir)
        upload_url     = get_or_create_release(token)
        mp3_url        = upload_mp3(token, upload_url, mp3_path)
        update_feed(mp3_url, mp3_path, meta, custom_title)
    
    push_feed(custom_title or meta["title"])
    
    print()
    print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    print(f"✅ Episodio agregado exitosamente")
    print(f"📡 RSS Feed: {GITHUB_PAGES}/feed.xml")
    print(f"💡 Primera vez? Registra el feed en Spotify for Podcasters:")
    print(f"   https://podcasters.spotify.com/")
    print("━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

if __name__ == "__main__":
    main()

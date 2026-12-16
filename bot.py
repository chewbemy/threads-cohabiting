#!/usr/bin/env python3
"""Threads autopost bot for Cohabiting 101.

One run = at most one original post, followed by a first reply from the
same account with a link (e.g. the free guide). Runs alternate
between a plain profile post and a post tagged for a Threads community.
Text is written by Claude and published through the official Threads API.
State lives in state/posted.json so that reruns never double-post and
Claude never repeats itself.

A ramp-up (config "ramp") raises the daily number of posts step by step
during the first days. Once every 24 hours the same run also publishes a "ghost post" (a question
that Threads archives by itself after 24 hours).

Env vars:
  ANTHROPIC_API_KEY     required (unless DRY_RUN with FAKE_TEXT)
  THREADS_ACCESS_TOKEN  required unless DRY_RUN=1
  THREADS_USER_ID       optional, default "me"
  ANTHROPIC_MODEL       optional, overrides config.json
  DRY_RUN=1             generate and print, publish nothing, save nothing
  FORCE=1               ignore the time window, gap and daily cap guards
"""
import datetime as dt
import difflib
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
STATE_FILE = ROOT / "state" / "posted.json"

THREADS_HOST = os.environ.get("THREADS_API_HOST", "https://graph.threads.net/v1.0")
THREADS_USER = os.environ.get("THREADS_USER_ID", "me")
DRY_RUN = os.environ.get("DRY_RUN") == "1"
FORCE = os.environ.get("FORCE") == "1"
PUBLISH_WAIT = int(os.environ.get("PUBLISH_WAIT", "5"))  # text needs no media processing
MAX_LEN = 450  # Threads allows 500; we keep a margin
CARD_RE = re.compile(r"^[A-Z0-9][A-Z0-9 ?!'&.-]{1,15}$")
CARD_FALLBACK = ["WHO WINS?", "PICK ONE", "GOAT?", "YOUR CALL", "ROUND ONE"]
CARD_SUB = {"debate": "FIGHT DEBATE", "style_wars": "STYLE WARS", "movies": "FIGHT FILMS",
            "legends": "LEGENDS ONLY"}


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- state
def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"counter": 0, "posts": []}


def save_state(state):
    state["posts"] = state["posts"][-400:]
    if "ghosts" in state:
        state["ghosts"] = state["ghosts"][-60:]
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def threads_len(text):
    """Threads counts emojis by their UTF-8 byte length; be conservative."""
    return sum(1 if ord(ch) < 0x2000 else len(ch.encode("utf-8")) for ch in text)


def emojis_in(text):
    """Symbols and pictographs in the text (variation selectors and joiners ignored)."""
    return [ch for ch in text if ord(ch) >= 0x2190 and ch not in "\ufe0f\u200d"]


def emoji_rule():
    e = CONFIG["emoji"]
    return (
        f"Emojis: use {e['min']} to {e['max']} per post, ONLY from this set: {' '.join(e['palette'])}. "
        f"{e['note']} Vary which ones you pick and where they sit (opening, between lines, "
        "closing); do not copy the emoji pattern of the recent posts."
    )


# ---------------------------------------------------------------- planning
def pick_rotating(options, recent, key):
    """Pick the option used least recently (never used first)."""
    last_seen = {}
    for i, post in enumerate(recent):
        last_seen[post.get(key)] = i
    return min(options, key=lambda o: last_seen.get(o["id"], -1))


def plan_post(state, allow_links=True):
    recent = state["posts"]
    counter = state["counter"] + 1
    products = [p for p in CONFIG["products"] if p.get("active", True)]
    communities = [c for c in CONFIG.get("communities", []) if c.get("active", True)]
    every = CONFIG.get("community_every", 0)

    # "focus": the post types that perform best get a fixed share of the posts
    focus = CONFIG.get("focus") or {}
    focus_ids = set(focus.get("pillars", []))
    use_focus = bool(focus_ids) and random.random() < focus.get("share", 0)

    community = None
    if communities and every and counter % every == 0:
        pool = communities
        if use_focus:
            pool = [c for c in communities if focus_ids & set(c["pillars"])] or communities
        community = pick_rotating(pool, [p for p in recent if p.get("community")], "community")

    product = None
    link_every = CONFIG.get("link_every", 0)
    if allow_links and products and link_every and counter % link_every == 0:
        pool = products
        if community:
            pool = [p for p in products if set(p["pillars"]) & set(community["pillars"])] or products
        product = pick_rotating(pool, [p for p in recent if p.get("product")], "product")

    allowed = {p["id"] for p in CONFIG["pillars"]}
    if community:
        allowed &= set(community["pillars"])
    if product and not use_focus and allowed & set(product["pillars"]):
        allowed &= set(product["pillars"])
    pillars = [p for p in CONFIG["pillars"] if p["id"] in allowed] or CONFIG["pillars"]
    if focus_ids:
        chosen = [p for p in pillars if (p["id"] in focus_ids) == use_focus]
        pillars = chosen or pillars
    pillar = pick_rotating(pillars, recent, "pillar")
    formats = [f for f in CONFIG["formats"]
               if ((pillar["id"] in f["pillars"]) if f.get("pillars") else (pillar["id"] not in focus_ids))]
    fmt = pick_rotating(formats or CONFIG["formats"], recent, "format")
    return counter, pillar, fmt, product, community


def ramp_day(state, now):
    """0 on the day of the first post, 1 the day after, and so on."""
    started = state.get("started")
    if not started:
        return 0
    return (now.date() - dt.date.fromisoformat(started)).days


def daily_cap(state, now):
    ramp = CONFIG.get("ramp") or {}
    steps = ramp.get("posts_per_day") or []
    full = CONFIG.get("max_posts_per_24h", 24)
    if not ramp.get("enabled") or not steps:
        return full
    day = ramp_day(state, now)
    return min(steps[day], full) if day < len(steps) else full


def links_allowed(state, now):
    ramp = CONFIG.get("ramp") or {}
    if not ramp.get("enabled"):
        return True
    return ramp_day(state, now) + 1 >= ramp.get("links_from_day", 1)


def should_run(state, now):
    """Return a reason to skip this run, or None to go ahead."""
    hours = CONFIG.get("active_hours_utc")
    start = 0
    window_minutes = 24 * 60
    if hours:
        start, end = hours["start"], hours["end"]
        inside = start <= now.hour < end if start < end else (now.hour >= start or now.hour < end)
        if not inside:
            return f"outside the active window ({start}:00-{end}:00 UTC)"
        window_minutes = ((end - start) % 24 or 24) * 60
    cap = daily_cap(state, now)
    posts = state["posts"]
    # "today" = the current window, which may run past midnight UTC
    elapsed = ((now.hour - start) % 24) * 60 + now.minute
    opened = now - dt.timedelta(minutes=elapsed, seconds=now.second)
    done = sum(1 for p in posts if dt.datetime.fromisoformat(p["date"]) >= opened)
    if done >= cap:
        return f"{done} posts today, cap is {cap} (day {ramp_day(state, now) + 1} of the ramp-up)"
    # spread today's posts evenly over the window: post number N is due at N/cap of it
    due = done * window_minutes / cap
    if elapsed + 5 < due:
        return f"next post is due {due - elapsed:.0f} minutes from now ({done}/{cap} done today)"
    if posts:
        last = dt.datetime.fromisoformat(posts[-1]["date"])
        minutes = (now - last).total_seconds() / 60
        # no catch-up bursts if the bot starts late in the day
        spacing = max(CONFIG.get("min_gap_minutes", 20), (window_minutes / cap) // 30 * 30 - 5)
        if minutes < spacing:
            return f"last post was {minutes:.0f} minutes ago (today's minimum spacing: {spacing:.0f})"
    return None


# ---------------------------------------------------------------- Claude
def build_prompt(pillar, fmt, product, recent_texts):
    v = CONFIG["voice"]
    rules = "\n".join(f"- {r}" for r in CONFIG["rules"])
    system = (
        f"You write posts for the Threads account of {v['name']}.\n"
        f"Who is writing: {v['persona']}\n"
        f"Tone: {v['tone']}\n"
        f"Language: {v['language']}.\n\n"
        f"Hard rules:\n{rules}\n- {emoji_rule()}\n"
        f"- The post must be at most {CONFIG['max_post_chars']} characters.\n"
        "- Output ONLY a JSON object, no markdown fences, no commentary."
    )
    user = [
        f"Write ONE original Threads post.",
        f"Theme: {pillar['name']} - {pillar['brief']}",
        f"Format: {fmt['name']} - {fmt['brief']}",
    ]
    if product:
        user.append(
            "This post will be followed by a reply from the same account that links to a "
            f"product: \"{product['name']}\" ({product['brief']}). The post itself must stand "
            "alone as valuable content and must NOT mention the product or any shop. "
            "Also write the reply: one or two warm, low-pressure sentences (max 180 characters) "
            "that connect the post to the product. Do not include any URL, price or discount "
            "code in the reply; they are added automatically."
        )
        user.append('Return: {"post": "...", "reply": "...", "card": "..."}')
    else:
        user.append('Return: {"post": "...", "card": "..."}')
    user.append(
        "\"card\" is the title printed on the picture that goes with the post: 1 to 3 English words, "
        "UPPERCASE, at most 14 characters, matching the post (e.g. WHO WINS?, GOAT?, PICK ONE, "
        "BEST FIGHT FILM?, STRIKER OR GRAPPLER?). No names of real people."
    )
    if recent_texts:
        joined = "\n---\n".join(recent_texts)
        user.append(
            "These are the most recent posts. Do not repeat their ideas, openings or "
            f"phrasing:\n---\n{joined}\n---"
        )
    return system, "\n\n".join(user)


LAST_MODEL = None


def call_openrouter(system, user, model):
    resp = None
    for attempt in range(2):
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}",
                "content-type": "application/json",
            },
            json={
                "model": model,
                "max_tokens": 1500,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
            timeout=90,
        )
        if resp.status_code in (429, 502, 503):
            time.sleep(8)
            continue
        break
    if resp.status_code != 200:
        raise RuntimeError(f"OpenRouter error {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    if data.get("error"):
        raise RuntimeError(f"OpenRouter error: {str(data['error'])[:300]}")
    return data["choices"][0]["message"].get("content") or ""


def call_anthropic(system, user, model):
    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 1500,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        },
        timeout=90,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Claude API error {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    if data.get("stop_reason") not in (None, "end_turn"):
        log(f"model stop_reason: {data.get('stop_reason')}")
    return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")


def call_claude(system, user):
    """Text model: tries the OpenRouter models in config "openrouter_models" first
    (GLM via OpenRouter, much cheaper), then falls back to Claude so posting never stops."""
    global LAST_MODEL
    if os.environ.get("OPENROUTER_API_KEY"):
        for model in CONFIG.get("openrouter_models", []):
            try:
                text = call_openrouter(system, user, model)
                if text.strip():
                    LAST_MODEL = model
                    log(f"text model: {model}")
                    return text
            except Exception as exc:  # noqa: BLE001
                log(f"{model} failed, trying the next model: {exc}")
    model = os.environ.get("ANTHROPIC_MODEL") or CONFIG["model"]
    LAST_MODEL = model
    log(f"text model: {model}")
    return call_anthropic(system, user, model)


def parse_json(raw):
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"no JSON object in model output: {raw[:200]!r}")
    return json.loads(raw[start : end + 1])


def check_text(text, recent_texts, limit, min_emoji=0, max_emoji=None):
    """Return a reason string if the text is not acceptable, else None."""
    if not text or not text.strip():
        return "empty"
    found = emojis_in(text)
    palette = set("".join(CONFIG["emoji"]["palette"]))
    outside = [ch for ch in found if ch not in palette]
    if outside:
        return f"emoji outside the allowed set: {' '.join(sorted(set(outside)))}"
    max_emoji = CONFIG["emoji"]["max"] if max_emoji is None else max_emoji
    if not min_emoji <= len(found) <= max_emoji:
        return f"{len(found)} emojis (allowed: {min_emoji} to {max_emoji})"
    if threads_len(text) > limit:
        return f"too long ({threads_len(text)} > {limit})"
    if re.search(r"https?://|www\.", text):
        return "contains a link"
    if text.count("#") > 1:
        return "more than one hashtag"
    low = text.lower()
    for banned in CONFIG.get("banned_phrases", []):
        if banned.lower() in low:
            return f"banned phrase: {banned}"
    for old in recent_texts:
        if difflib.SequenceMatcher(None, low, old.lower()).ratio() > 0.6:
            return "too similar to a recent post"
    return None


def generate(pillar, fmt, product, state):
    recent_texts = [p["text"] for p in state["posts"][-CONFIG.get("memory_posts", 25):]]
    system, user = build_prompt(pillar, fmt, product, recent_texts)
    problem = None
    for attempt in range(1, 4):
        prompt = user if not problem else f"{user}\n\nYour previous attempt was rejected: {problem}. Fix it. Reply with ONLY the JSON object, no other text."
        try:
            out = parse_json(call_claude(system, prompt))
        except (ValueError, json.JSONDecodeError) as exc:
            problem = f"invalid JSON ({exc})"
            log(f"attempt {attempt}: {problem}")
            continue
        post = (out.get("post") or "").strip()
        reply = (out.get("reply") or "").strip() if product else ""
        problem = check_text(post, recent_texts, CONFIG["max_post_chars"], min_emoji=CONFIG["emoji"]["min"])
        max_words = CONFIG.get("max_words")
        if not problem and max_words and len(re.findall(r"[A-Za-z0-9']+", post)) > max_words:
            problem = f"more than {max_words} words"
        if not problem and product:
            problem = check_text(reply, [], 200, max_emoji=1)
            if problem:
                problem = f"reply {problem}"
        if not problem:
            if (CONFIG.get("visual") or {}).get("card_from_post"):
                card = " ".join("".join(ch for ch in post if ord(ch) < 0x2190).split())
                return post, reply, card
            card = (out.get("card") or "").strip().upper()
            if not CARD_RE.match(card):
                card = random.choice(CARD_FALLBACK)
            return post, reply, card
        log(f"attempt {attempt}: {problem}")
    raise RuntimeError(f"could not get a valid post after 3 attempts: {problem}")


def generate_ghost(state):
    g = CONFIG["ghost"]
    v = CONFIG["voice"]
    recent = [p["text"] for p in state.get("ghosts", [])[-30:]]
    system = (
        f"You write for the Threads account of {v['name']}.\nTone: {v['tone']}\n"
        f"Language: {v['language']}.\n- {emoji_rule()}\n"
        "- No links, no hashtags, no product or shop mentions, no engagement bait.\n"
        "- Never state today's date, weekday, season, moon phase or sky positions.\n"
        "- Output ONLY a JSON object, no markdown fences."
    )
    user = (
        f"Write ONE short question for a Threads ghost post (it disappears after 24 hours and "
        f"people answer privately). {g['brief']} Maximum {g['max_chars']} characters.\n"
        'Return: {"post": "..."}'
    )
    if recent:
        user += "\n\nRecent questions, do not repeat their ideas:\n- " + "\n- ".join(recent)
    problem = None
    for attempt in range(1, 4):
        prompt = user if not problem else f"{user}\n\nYour previous attempt was rejected: {problem}. Fix it. Reply with ONLY the JSON object, no other text."
        try:
            text = (parse_json(call_claude(system, prompt)).get("post") or "").strip()
        except (ValueError, json.JSONDecodeError) as exc:
            problem = f"invalid JSON ({exc})"
            continue
        problem = check_text(text, recent, g["max_chars"], min_emoji=CONFIG["emoji"]["min"])
        if not problem and "?" not in text:
            problem = "it is not a question"
        if not problem:
            return text
        log(f"ghost attempt {attempt}: {problem}")
    raise RuntimeError(f"could not get a valid ghost question: {problem}")


def ghost_due(state, now):
    g = CONFIG.get("ghost") or {}
    if not g.get("enabled"):
        return False
    ghosts = state.get("ghosts", [])
    if not ghosts:
        return True
    last = dt.datetime.fromisoformat(ghosts[-1]["date"])
    return (now - last).total_seconds() >= g.get("every_hours", 24) * 3600 - 600


def run_ghost(state):
    text = generate_ghost(state)
    log("\n--- GHOST POST ---\n" + text)
    if DRY_RUN:
        return
    ghost_id = publish(text, extra={"is_ghost_post": "true"})
    log(f"Published ghost post {ghost_id}")
    state.setdefault("ghosts", []).append(
        {"date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "text": text, "thread_id": ghost_id}
    )
    save_state(state)


def build_reply(reply_intro, product):
    parts = [reply_intro]
    coupon = CONFIG.get("coupon") or {}
    if coupon.get("code"):
        parts.append(coupon["text"].format(code=coupon["code"]))
    parts.append(product["url"])
    text = "\n\n".join(parts)
    if threads_len(text) > MAX_LEN:
        text = "\n\n".join([reply_intro, product["url"]])
    return text


# ---------------------------------------------------------------- Threads
def threads_post(path, params):
    token = os.environ["THREADS_ACCESS_TOKEN"]
    resp = requests.post(
        f"{THREADS_HOST}/{path}", data={**params, "access_token": token}, timeout=60
    )
    try:
        body = resp.json()
    except ValueError:
        body = {"raw": resp.text[:300]}
    if resp.status_code != 200 or "id" not in body:
        raise RuntimeError(f"Threads API error on {path} ({resp.status_code}): {body}")
    return body["id"]


def publish(text, reply_to=None, topic_tag=None, extra=None):
    params = {"media_type": "TEXT", "text": text, **(extra or {})}
    if reply_to:
        params["reply_to_id"] = reply_to
    elif topic_tag:
        params["topic_tag"] = topic_tag
    container = threads_post(f"{THREADS_USER}/threads", params)
    time.sleep(PUBLISH_WAIT)  # short pause, then retry below if the container is not ready
    last = None
    for attempt in range(3):
        try:
            return threads_post(f"{THREADS_USER}/threads_publish", {"creation_id": container})
        except RuntimeError as exc:
            last = exc
            log(f"publish attempt {attempt + 1} failed: {exc}")
            time.sleep(15)
    raise last


# ---------------------------------------------------------------- pictures (made by code)
def git(*args):
    out = subprocess.run(["git", "-c", "user.name=threads-bot",
                          "-c", "user.email=threads-bot@users.noreply.github.com", *args],
                         cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {out.stderr.strip()[:400]}")
    return out.stdout.strip()


def push_media(path, keep_days):
    """Commit the picture (and drop old ones) so that it has a public URL."""
    cutoff = time.time() - keep_days * 86400
    for old in path.parent.iterdir():
        if old != path and old.suffix in (".mp4", ".jpg") and old.stat().st_mtime < cutoff:
            old.unlink()
    git("add", "-A", str(path.parent.relative_to(ROOT)))
    git("commit", "-m", f"media: {path.name}")
    for attempt in range(3):
        try:
            git("pull", "--rebase")
            git("push")
            break
        except RuntimeError as exc:
            if attempt == 2:
                raise
            log(f"push retry: {exc}")
            time.sleep(5)
    return git("rev-parse", "HEAD")


def media_url(rel_path, sha):
    repo = os.environ.get("GITHUB_REPOSITORY", CONFIG.get("repo", "chewbemy/threads-8workouts"))
    if (CONFIG.get("visual") or {}).get("host", "raw") == "raw":
        return f"https://raw.githubusercontent.com/{repo}/{sha}/{rel_path}"
    return f"https://cdn.jsdelivr.net/gh/{repo}@{sha}/{rel_path}"


def wait_for_url(url, seconds=90):
    for _ in range(seconds // 5):
        try:
            if requests.head(url, timeout=15, allow_redirects=True).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(5)
    raise RuntimeError(f"media not reachable at {url} (is the repository public?)")


def publish_media(kind, url, text, topic_tag=None, wait_max=300):
    params = {"media_type": kind, "text": text}
    params["video_url" if kind == "VIDEO" else "image_url"] = url
    if topic_tag:
        params["topic_tag"] = topic_tag
    container = threads_post(f"{THREADS_USER}/threads", params)
    token = os.environ["THREADS_ACCESS_TOKEN"]
    waited = 0
    while waited < wait_max:
        time.sleep(5 if kind == "IMAGE" else 10)
        waited += 5 if kind == "IMAGE" else 10
        st = requests.get(f"{THREADS_HOST}/{container}",
                          params={"fields": "status,error_message", "access_token": token}, timeout=30).json()
        if st.get("status") == "FINISHED":
            return threads_post(f"{THREADS_USER}/threads_publish", {"creation_id": container})
        if st.get("status") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Threads could not process the media: {st}")
    raise RuntimeError("Threads did not finish processing the media in time")


def make_picture(state, counter, card, pillar, now):
    """2 posts out of 3: still image; 1 out of 3: animated engraving. Returns (kind, path, figure)."""
    from visuals import render
    vis = CONFIG["visual"]
    used = [p.get("figure") for p in state["posts"] if p.get("figure")]
    figs = render.figures()
    last = {f: i for i, f in enumerate(used)}
    fig = min(figs, key=lambda f: (last.get(f, -1), random.random()))
    animated = counter % vis.get("animated_every", 3) == 0
    subject = {"figure": fig, "title": card, "subtitle": CARD_SUB.get(pillar["id"], "8WORKOUTS")}
    media_dir = ROOT / vis.get("media_dir", "media")
    media_dir.mkdir(exist_ok=True)
    stem = f"{now.strftime('%Y%m%d-%H%M%S')}-{fig}"
    seed = random.randrange(10 ** 9)
    t0 = time.time()
    if animated:
        path = media_dir / f"{stem}.mp4"
        render.render(subject, seed, str(path))
    else:
        path = media_dir / f"{stem}.jpg"
        render.still(subject, seed, str(path))
    log(f"Rendered {path.name} in {time.time() - t0:.0f}s ({path.stat().st_size // 1024} KB)")
    return ("VIDEO" if animated else "IMAGE"), path, fig


# ---------------------------------------------------------------- main
def main():
    state = load_state()
    now = dt.datetime.now(dt.timezone.utc)
    if not (FORCE or DRY_RUN):
        skip = should_run(state, now)
        if skip:
            log(f"Skipping: {skip}.")
            return 0

    if ghost_due(state, now):
        try:
            run_ghost(state)
        except RuntimeError as exc:  # the regular post must go out anyway
            log(f"Ghost post failed: {exc}")

    counter, pillar, fmt, product, community = plan_post(state, links_allowed(state, now))
    log(
        f"Post #{counter} | {'community: ' + community['topic_tag'] if community else 'profile post'}"
        f" | theme: {pillar['id']} | format: {fmt['id']} | product: {product['id'] if product else '-'}"
    )

    post, reply_intro, card = generate(pillar, fmt, product, state)
    reply = build_reply(reply_intro, product) if product else ""
    log("\n--- POST ---\n" + post)
    if reply:
        log("\n--- FIRST REPLY ---\n" + reply)

    tag = community["topic_tag"] if community else None
    kind, figure, thread_id = "TEXT", None, None
    if (CONFIG.get("visual") or {}).get("enabled"):
        try:
            kind, path, figure = make_picture(state, counter, card, pillar, now)
            log(f"Picture: {kind} | figure {figure} | title {card}")
            if DRY_RUN:
                log("\nDRY_RUN=1: picture rendered, nothing published, state not saved.")
                return 0
            sha = push_media(path, CONFIG["visual"].get("keep_days", 3))
            url = media_url(str(path.relative_to(ROOT)), sha)
            wait_for_url(url)
            thread_id = publish_media(kind, url, post, topic_tag=tag)
        except Exception as exc:  # nothing went out: fall back to a text post
            log(f"Picture post not possible this time ({exc}); posting text instead.")
            kind, figure, thread_id = "TEXT", None, None

    if DRY_RUN:
        log("\nDRY_RUN=1: nothing published, state not saved.")
        return 0

    if not thread_id:
        thread_id = publish(post, topic_tag=tag)
    log(f"\nPublished {kind.lower()} post {thread_id}")
    entry = {
        "date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "text": post,
        "pillar": pillar["id"],
        "format": fmt["id"],
        "model": LAST_MODEL,
        "media": kind,
        "figure": figure,
        "card": card,
        "product": product["id"] if product else None,
        "community": community["id"] if community else None,
        "thread_id": thread_id,
        "reply_id": None,
    }
    state["counter"] = counter
    state.setdefault("started", entry["date"][:10])
    state["posts"].append(entry)
    save_state(state)  # save right away: a failed reply must not cause a duplicate post

    if reply:
        try:
            entry["reply_id"] = publish(reply, reply_to=thread_id)
            log(f"Published reply {entry['reply_id']}")
            save_state(state)
        except RuntimeError as exc:
            log(f"Post is live but the reply failed: {exc}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

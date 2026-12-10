"""Plate Check: what's good here tonight?"""
import base64
import io
import uuid
from html import escape

import qrcode
import streamlit as st
from PIL import Image, ImageOps
from supabase import create_client

VIEW = st.query_params.get("view")
st.set_page_config(page_title="Plate Check", page_icon="🍽️",
                   layout="wide" if VIEW == "screen" else "centered")
BUCKET = "tonight-photos"
FACES = {1: "😖", 2: "😕", 3: "😐", 4: "🙂", 5: "😍"}
LABELS = {1: "Never again", 2: "Meh", 3: "Not bad", 4: "Would eat again", 5: "Marry me"}
ON_SCREEN = {1, 4, 5}  # comments with these scores can show on the big screen

st.html("""<style>
.block-container {padding-top: 4.5rem; max-width: 640px}
.banner {background:linear-gradient(120deg,#2B1D14 0%,#7A2417 55%,#F08A24 130%); color:#FFF9F0;
  border-radius:20px; padding:18px 22px}
.banner h1 {color:#FFF9F0; margin:0; padding:0; font-size:2.5rem; line-height:1.1; font-weight:900; letter-spacing:-.02em}
.banner p {margin:8px 0 0; font-size:1.15rem; line-height:1.3; font-weight:600; color:#FFD9A0}
.hero {background:#D6402B; color:#FFF9F0; border-radius:20px; padding:22px 24px}
.hero small {text-transform:uppercase; letter-spacing:.08em; opacity:.9}
.hero h2 {color:#FFF9F0; margin:4px 0; padding:0; font-size:2rem; overflow-wrap:anywhere}
.dish {font-size:1.15rem; font-weight:700; overflow-wrap:anywhere}
.count {opacity:.75; font-size:.9rem}
[class*="st-key-faces"] {flex-wrap:nowrap; gap:6px}
[class*="st-key-faces"] > div {flex:1 1 0; min-width:0}
[class*="st-key-faces"] button {padding:6px 0; min-height:52px}
[class*="st-key-faces"] button p {font-size:1.15rem; white-space:nowrap}
</style>""")


BANNER = ("<div class='banner'><h1>🍽️ Plate Check</h1>"
          "<p>Don't trust the menu. Trust the room.</p></div>")


def client():
    """One Supabase client per visitor, so sessions are never shared."""
    if "sb" not in st.session_state:
        st.session_state.sb = create_client(
            st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_PUBLISHABLE_KEY"]
        )
    return st.session_state.sb


def guest_id():
    """Sign the visitor in anonymously the first time they do something."""
    if "uid" not in st.session_state:
        st.session_state.uid = client().auth.sign_in_anonymously().user.id
    return st.session_state.uid


def photo_url(path):
    return client().storage.from_(BUCKET).get_public_url(path).rstrip("?")


def shrink(upload):
    """Resize and re-encode, which also drops location data from the photo."""
    image = ImageOps.exif_transpose(Image.open(upload)).convert("RGB")
    image.thumbnail((1000, 1000))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=80)
    return out.getvalue()


def vote(dish_id, score):
    try:
        uid = guest_id()  # sign in before building the request
        client().table("tonight_votes").upsert(
            {"dish_id": dish_id, "user_id": uid, "score": score}
        ).execute()
        st.session_state.setdefault("mine", {})[dish_id] = score
        st.session_state.commenting = dish_id
        st.session_state.redraw = True
    except Exception as error:
        print("vote failed:", error)
        st.toast("That score didn't save. Please tap again.", icon="⚠️")


def stop_commenting():
    st.session_state.commenting = None
    st.session_state.redraw = True


def start_commenting(dish_id):
    st.session_state.commenting = dish_id
    st.session_state.redraw = True


def comment_form(dish_id, score):
    """Optional note for a dish. Scores of 2 and 3 stay private."""
    box, pick = f"note{dish_id}", f"pick{dish_id}"

    def send():
        text = st.session_state[box].strip()
        final = score or st.session_state.get(pick)
        if not final:
            st.toast("Pick a face for your score too, then send.", icon="👆")
            return
        if text or not score:
            row = {"dish_id": dish_id, "score": final}
            if text:
                row |= {"comment": text, "shared": final in ON_SCREEN}
            try:
                row["user_id"] = guest_id()
                client().table("tonight_votes").upsert(row).execute()
                st.session_state.setdefault("mine", {})[dish_id] = final
                st.toast("Thanks for your comment!" if text else "Score saved!", icon="💌")
            except Exception as error:
                print("comment failed:", error)
                st.toast("Your comment didn't send. Please try again.", icon="⚠️")
                return
        stop_commenting()

    if score:
        st.html(f"<b>You said: {FACES[score]} {LABELS[score]}!</b>")
        privacy = ("It may show on the big screen, without your name." if score in ON_SCREEN
                   else "Only the owner will see it.")
    else:
        privacy = "With a 1, 4 or 5 it may show on the big screen, without your name. A 2 or 3 stays private."
    with st.form(f"form{dish_id}", border=False):
        if not score:
            st.radio("Your score", list(FACES), index=None, horizontal=True, key=pick,
                     format_func=lambda n: f"{FACES[n]} {n}")
        st.text_area(f"💬 Your comment (optional). {privacy}", key=box,
                     max_chars=300, height=80, placeholder="Too salty, loved the crust…")
        st.form_submit_button("Send comment", on_click=send, type="primary", width="stretch")
    st.button("No thanks", key=f"no{dish_id}", on_click=stop_commenting, width="stretch")


def nearest(average):
    """The whole score, 1 to 5, closest to an average."""
    return min(5, max(1, int(average + 0.5)))


def totals(dish):
    if not dish["votes"]:
        return "No scores yet. Be the first!"
    face, label = FACES[nearest(dish["average"])], LABELS[nearest(dish["average"])]
    people = "1 score" if dish["votes"] == 1 else f"{dish['votes']} scores"
    return f"{face} <b>{dish['average']:.1f}</b> {label} · {people}"


def board():
    if st.session_state.pop("redraw", False):
        st.rerun(scope="app")
    commenting = st.session_state.get("commenting")
    try:
        dishes = client().rpc("tonight_scores").execute().data
    except Exception as error:
        print("board failed:", error)
        st.warning("Reconnecting to the kitchen…")
        return
    if not dishes:
        st.info("The menu is on its way. Check back in a minute!")
        return
    if commenting:  # keep the order still while someone is typing
        places = st.session_state.get("places", {})
        dishes.sort(key=lambda d: places.get(d["id"], len(places)))
    else:
        st.session_state.places = {d["id"]: n for n, d in enumerate(dishes)}
    top = dishes[0]
    if top["votes"] and top["average"] >= 3:
        st.html(f"<div class='hero'><small>Get this first</small>"
                f"<h2>{escape(top['name'])}</h2>{totals(top)}</div>")
    mine = st.session_state.get("mine", {})
    for place, dish in enumerate(dishes, 1):
        with st.container(border=True):
            if dish["photo_path"]:
                st.image(photo_url(dish["photo_path"]), width="stretch")
            st.html(f"<div class='dish'>{place}. {escape(dish['name'])}</div>"
                    f"<div class='count'>{totals(dish)}</div>")
            with st.container(horizontal=True, key=f"faces{dish['id']}"):
                for score, face in FACES.items():
                    st.button(f"{face} {score}", key=f"v{score}{dish['id']}",
                              on_click=vote, args=(dish["id"], score), width="stretch",
                              type="primary" if mine.get(dish["id"]) == score else "secondary")
            if commenting == dish["id"]:
                comment_form(dish["id"], mine.get(dish["id"]))
            else:
                st.button("💬 Add a comment", key=f"c{dish['id']}", width="stretch",
                          on_click=start_commenting, args=(dish["id"],))


def add_dish():
    with st.form("add", clear_on_submit=True):
        name = st.text_input("Dish or drink", max_chars=60, placeholder="🍕 Margherita pizza")
        photo = st.file_uploader("Photo (optional, guests will see it)",
                                 type=["jpg", "jpeg", "png", "webp"])
        sent = st.form_submit_button("Add to the menu", type="primary", width="stretch")
    if not sent:
        return
    name = " ".join(name.split())
    if len(name) < 2:
        st.error("Give it a name first.")
        return
    path = None
    if photo:
        try:
            path = f"{st.session_state.owner}/{uuid.uuid4()}.jpg"
            client().storage.from_(BUCKET).upload(
                path, shrink(photo), {"content-type": "image/jpeg"})
        except Exception as error:
            print("photo failed:", error)
            path = None
            st.warning("The photo didn't upload, so I'm adding it without one.")
    try:
        client().table("tonight_dishes").insert(
            {"name": name, "photo_path": path}, returning="minimal").execute()
        st.success(f"{name} is on the menu!")
    except Exception as error:
        print("add failed:", error)
        if getattr(error, "code", "") == "23505":
            st.info("That one is already on the menu.")
        else:
            st.error("That didn't save. Please try again.")


def set_hidden(dish_id, hidden):
    try:
        client().table("tonight_dishes").update({"hidden": hidden}).eq("id", dish_id).execute()
    except Exception as error:
        print("hide failed:", error)
        st.toast("That didn't save. Please try again.", icon="⚠️")


def owner_login():
    with st.form("login"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        sent = st.form_submit_button("Log in", type="primary", width="stretch")
    if not sent:
        return
    try:
        user = client().auth.sign_in_with_password({"email": email.strip(), "password": password}).user
        if client().rpc("tonight_is_owner").execute().data is True:
            st.session_state.owner = user.id
            st.rerun()
        st.session_state.pop("sb")
        st.error("This account isn't the owner.")
    except Exception as error:
        print("login failed:", type(error).__name__)
        st.error("That login didn't work. Check the email and password.")


def unshare(dish_id, user_id):
    try:
        client().rpc("tonight_unshare", {"p_dish": dish_id, "p_user": user_id}).execute()
    except Exception as error:
        print("unshare failed:", error)
        st.toast("That didn't save. Please try again.", icon="⚠️")


@st.fragment(run_every=10)
def owner_comments():
    try:
        notes = client().table("tonight_votes").select(
            "dish_id, user_id, score, comment, shared, tonight_dishes(name)").not_.is_("comment", "null").order(
            "created_at", desc=True).limit(200).execute().data
    except Exception as error:
        print("comments failed:", error)
        st.warning("Couldn't load comments. Trying again…")
        return
    for title, group in (
        ("Needs attention", [n for n in notes if (n["score"] or 3) <= 2]),
        ("Everything else", [n for n in notes if (n["score"] or 3) > 2]),
    ):
        st.subheader(f"{title} ({len(group)})")
        for note in group:
            with st.container(border=True):
                st.html(f"<div class='dish'>{FACES.get(note['score'], '')} "
                        f"{escape(note['tonight_dishes']['name'])}</div>{escape(note['comment'])}")
                if note["shared"] and note["score"] in ON_SCREEN:
                    st.button("Take off the big screen", on_click=unshare,
                              args=(note["dish_id"], note["user_id"]),
                              key=f"u{note['dish_id']}{note['user_id']}")


def owner_menu():
    add_dish()
    for dish in client().table("tonight_dishes").select("id, name, hidden").order(
            "created_at").execute().data:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.write(dish["name"] + (" (hidden)" if dish["hidden"] else ""))
            st.button("Show" if dish["hidden"] else "Hide", key=f"h{dish['id']}",
                      on_click=set_hidden, args=(dish["id"], not dish["hidden"]))


def owner_page():
    st.title("🍽️ Plate Check owner")
    if "owner" not in st.session_state:
        owner_login()
        return
    comments, menu = st.tabs(["💬 Comments", "📋 Menu"])
    with comments:
        owner_comments()
    with menu:
        owner_menu()


def app_url():
    return (st.context.url or "").split("?")[0]


def qr_png(url):
    picture = io.BytesIO()
    qrcode.make(url).save(picture, "PNG")
    return picture.getvalue()


def share():
    url = app_url()
    if not url:
        return
    with st.expander("📱 Share with the room"):
        st.image(qr_png(url), width=260)
        st.code(url, language=None)
        st.link_button("📺 Open the big screen", f"{url}?view=screen", width="stretch")


@st.fragment(run_every=5)
def screen():
    """Public display: every score, for people choosing what to eat."""
    try:
        dishes = client().rpc("tonight_scores").execute().data
        wall = client().rpc("tonight_wall").execute().data
    except Exception as error:
        print("screen failed:", error)
        st.warning("Reconnecting to the kitchen…")
        return
    try:
        hot = client().rpc("tonight_hot").execute().data
    except Exception as error:  # a missing badge shouldn't take the screen down
        print("hot failed:", error)
        hot = None
    scored = [d["id"] for d in dishes if d["votes"]]
    coldest = scored[-1] if len(scored) > 1 else None
    rows = ""
    for place, dish in enumerate(dishes, 1):
        if dish["votes"]:
            face = FACES[nearest(dish["average"])]
            people = "1 score" if dish["votes"] == 1 else f"{dish['votes']} scores"
            score = f"<b>{face} {dish['average']:.1f}</b><small>{people}</small>"
        else:
            score = "<small>No scores yet</small>"
        king = place == 1 and dish["votes"]
        titles = [title for title, won in (
            ("👑 King of the Table", king),
            ("🔥 On Fire", dish["id"] == hot),
            ("🧊 Left in the Cold", dish["id"] == coldest),
        ) if won]
        badge = f"<em>{' · '.join(titles)}</em>" if titles else ""
        rows += (f"<div class='row{' best' if king else ''}'>"
                 f"<span>{place}. {escape(dish['name'])}{badge}</span><span class='score'>{score}</span></div>")
    # The screen redraws every 5 seconds, so each redraw moves on to the next comment.
    turn = st.session_state.turn = st.session_state.get("turn", -1) + 1

    def quotes(notes, empty):
        if not notes:
            return f"<p><small>{empty}</small></p>"
        q = notes[turn % len(notes)]
        return f"<p>{FACES[q['score']]} “{escape(q['comment'])}”<br><small>{escape(q['name'])}</small></p>"

    happy = quotes([q for q in wall if q["score"] >= 4], "Loved something? Scan and tell everyone.")
    roast = quotes([q for q in wall if q["score"] == 1], "Nobody has roasted the food. Yet.")
    legend = "".join(f"<div>{FACES[n]} {n} · {LABELS[n]}</div>" for n in FACES)
    url = app_url()
    code = (f"<img alt='QR code to score the food' "
            f"src='data:image/png;base64,{base64.b64encode(qr_png(url)).decode()}'>") if url else ""
    st.html(f"""<style>
.stApp .block-container {{max-width:none !important; padding:4.5rem 2.5rem 1rem !important}}
.wall {{display:flex; gap:28px; flex-wrap:wrap}}
.side {{flex:1 1 220px; max-width:340px}}
.side .banner h1 {{font-size:2.1rem}}
.side .banner {{margin-bottom:12px}}
.side img {{width:100%; max-width:280px; border-radius:16px; margin:12px 0}}
.side > p {{font-size:1.1rem; margin:0}}
.note p {{overflow-wrap:anywhere}}
.list {{flex:3 1 320px; columns:2 270px; column-gap:24px}}
.row {{break-inside:avoid; display:flex; justify-content:space-between; align-items:center; gap:12px;
  padding:9px 14px; margin-bottom:8px; border-radius:12px; background:#FBEBD3; font-size:1.2rem; font-weight:600}}
.row span:first-child {{overflow-wrap:anywhere}}
.row.best {{background:#D6402B; color:#FFF9F0}}
.row em {{display:block; font-style:normal; font-size:.95rem; font-weight:700}}
.note {{border-radius:16px; padding:14px 16px; margin-bottom:16px}}
.note h3 {{margin:0 0 6px; padding:0; font-size:1.4rem}}
.note {{min-height:170px}}
.note p {{margin:0; font-size:1.3rem; line-height:1.3}}
.happy {{background:#DDF3E4}}
.roast {{background:#2B1D14; color:#FFF9F0}}
.roast h3 {{color:#FFF9F0}}
.legend {{font-size:1.05rem; line-height:1.6; margin-bottom:12px}}
.score {{white-space:nowrap; text-align:right}}
.score small {{font-weight:400; margin-left:8px}}
@media (max-width:1500px) {{.list {{columns:2 235px; column-gap:12px}} .row {{font-size:.92rem; padding:5px 10px; margin-bottom:5px}} .row em {{font-size:.8rem}}}}
</style><div class="wall"><div class="side">{BANNER}
<p><b>What's good here tonight?</b> Scan to score what you tried.</p>{code}<div class="legend">{legend}</div></div>
<div class="list">{rows}</div>
<div class="side"><div class="note happy"><h3>😍 Happy plates</h3>{happy}</div>
<div class="note roast"><h3>😖 Roast corner</h3>{roast}</div></div></div>""")


def missing_settings():
    """Names of the Supabase settings this deployment still needs."""
    try:
        return [n for n in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY") if not st.secrets.get(n)]
    except Exception as error:
        return [f"readable secrets ({type(error).__name__})"]


missing = missing_settings()
if missing:
    st.error("Setup needed in Streamlit Secrets. Missing: " + ", ".join(missing))
    st.stop()
if VIEW == "owner":
    owner_page()
elif VIEW == "screen":
    screen()
else:
    st.html(BANNER)
    st.markdown("**What's good here tonight?** Tap a face to score what you tried, then add a comment if you like. The best rises to the top.")
    st.caption(" · ".join(f"{FACES[n]} {LABELS[n]}" for n in FACES))
    # The list refreshes itself, except while this guest is writing a comment.
    st.fragment(board, run_every=None if st.session_state.get("commenting") else 5)()
    share()

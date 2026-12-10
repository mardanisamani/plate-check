"""Plate Check: what's good here tonight?"""
import io
import uuid
from html import escape

import qrcode
import streamlit as st
from PIL import Image, ImageOps
from supabase import create_client

st.set_page_config(page_title="Plate Check", page_icon="🍽️", layout="centered")
BUCKET = "tonight-photos"
FACES = {1: "😖", 2: "😕", 3: "😐", 4: "🙂", 5: "😍"}

st.html("""<style>
.block-container {padding-top: 2.5rem; max-width: 640px}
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
    except Exception as error:
        print("vote failed:", error)
        st.toast("That vote didn't save. Please tap again.", icon="⚠️")


def totals(dish):
    if not dish["votes"]:
        return "No scores yet. Be the first!"
    face = FACES[min(5, max(1, int(dish["average"] + 0.5)))]
    people = "1 score" if dish["votes"] == 1 else f"{dish['votes']} scores"
    return f"{face} <b>{dish['average']:.1f}</b> out of 5 · {people}"


@st.fragment(run_every=5)
def board():
    try:
        dishes = client().rpc("tonight_scores").execute().data
    except Exception as error:
        print("board failed:", error)
        st.warning("Reconnecting to the kitchen…")
        return
    if not dishes:
        st.info("Nothing on the table yet. Add the first thing you see!")
        return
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


def add_dish():
    with st.expander("➕ Add something you see"):
        with st.form("add", clear_on_submit=True):
            name = st.text_input("What is it?", max_chars=60, placeholder="Margherita pizza")
            photo = st.file_uploader("Photo (optional, everyone will see it)",
                                     type=["jpg", "jpeg", "png", "webp"])
            sent = st.form_submit_button("Add it", type="primary", width="stretch")
        if not sent:
            return
        name = " ".join(name.split())
        if len(name) < 2:
            st.error("Give it a name first.")
            return
        try:
            uid = guest_id()
        except Exception as error:
            print("sign-in failed:", error)
            st.error("Couldn't connect. Please try again in a moment.")
            return
        path = None
        if photo:
            try:
                path = f"{uid}/{uuid.uuid4()}.jpg"
                client().storage.from_(BUCKET).upload(
                    path, shrink(photo), {"content-type": "image/jpeg"})
            except Exception as error:
                print("photo failed:", error)
                path = None
                st.warning("The photo didn't upload, so I'm adding it without one.")
        try:
            client().table("tonight_dishes").insert(
                {"name": name, "photo_path": path}, returning="minimal").execute()
            st.success(f"{name} is on the list!")
        except Exception as error:
            print("add failed:", error)
            if getattr(error, "code", "") == "23505":
                st.info("That one is already on the list. Give it a score!")
            else:
                st.error("That didn't save. Please try again.")


def share():
    url = (st.context.url or "").split("?")[0]
    if not url:
        return
    with st.expander("📱 Share with the room"):
        picture = io.BytesIO()
        qrcode.make(url).save(picture, "PNG")
        st.image(picture.getvalue(), width=260)
        st.code(url, language=None)


def missing_settings():
    """Names of the Supabase settings this deployment still needs."""
    try:
        return [n for n in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY") if not st.secrets.get(n)]
    except Exception as error:
        return [f"readable secrets ({type(error).__name__})"]


st.title("🍽️ Plate Check")
st.markdown("**What's good here tonight?** Score what you tried from 1 to 5. The best rises to the top.")
missing = missing_settings()
if missing:
    st.error("Setup needed in Streamlit Secrets. Missing: " + ", ".join(missing))
    st.stop()
add_dish()
board()
share()

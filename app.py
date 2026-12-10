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
        st.session_state.commenting = dish_id
        st.session_state.redraw = True
    except Exception as error:
        print("vote failed:", error)
        st.toast("That score didn't save. Please tap again.", icon="⚠️")


def stop_commenting():
    st.session_state.commenting = None
    st.session_state.redraw = True


def comment_form(dish_id):
    """Optional note under the dish just scored. Only the owner can read it."""
    box = f"note{dish_id}"

    def send():
        text = st.session_state[box].strip()
        if text:
            try:
                uid = guest_id()
                client().table("tonight_votes").update({"comment": text}).eq(
                    "dish_id", dish_id).eq("user_id", uid).execute()
                st.toast("Thanks! Your comment was sent privately.", icon="💌")
            except Exception as error:
                print("comment failed:", error)
                st.toast("Your comment didn't send. Please try again.", icon="⚠️")
                return
        stop_commenting()

    with st.form(f"form{dish_id}", border=False):
        st.text_area("Score saved! Want to say why? (only the owner sees this)", key=box,
                     max_chars=300, height=80, placeholder="Too salty, loved the crust…")
        st.form_submit_button("Send comment", on_click=send, type="primary", width="stretch")
    st.button("No thanks", key=f"no{dish_id}", on_click=stop_commenting, width="stretch")


def totals(dish):
    if not dish["votes"]:
        return "No scores yet. Be the first!"
    face = FACES[min(5, max(1, int(dish["average"] + 0.5)))]
    people = "1 score" if dish["votes"] == 1 else f"{dish['votes']} scores"
    return f"{face} <b>{dish['average']:.1f}</b> out of 5 · {people}"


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
                comment_form(dish["id"])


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


@st.fragment(run_every=10)
def owner_comments():
    try:
        notes = client().table("tonight_votes").select(
            "score, comment, tonight_dishes(name)").not_.is_("comment", "null").order(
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


missing = missing_settings()
if missing:
    st.error("Setup needed in Streamlit Secrets. Missing: " + ", ".join(missing))
    st.stop()
if st.query_params.get("view") == "owner":
    owner_page()
else:
    st.title("🍽️ Plate Check")
    st.markdown("**What's good here tonight?** Score what you tried from 1 to 5. The best rises to the top.")
    # The list refreshes itself, except while this guest is writing a comment.
    st.fragment(board, run_every=None if st.session_state.get("commenting") else 5)()
    share()

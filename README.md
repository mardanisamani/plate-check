# 🍽️ Plate Check

### Don't trust the menu. Trust the room.

**What's good here tonight?** Score what you tried from 1 to 5, and the best food and drinks in the room rise to the top, live.

Built at Supabase Builder Day Toronto, December 10, 2026.

## 👉 [Vote here: score the food](https://mardanisamani-plate-check-app-dcz42n.streamlit.app)

No sign-up. Open the link, tap a face, and add a comment if you like:

https://mardanisamani-plate-check-app-dcz42n.streamlit.app

📺 **[See the live ranking on the big screen](https://mardanisamani-plate-check-app-dcz42n.streamlit.app/?view=screen)**

## Why

You walk up to a table full of food and don't know what to pick. The people who already tried it do. Plate Check lets them tell you in one tap, with no app to install and no sign-up.

## Three views

| View | Who it's for | What it does |
| --- | --- | --- |
| [Guest](https://mardanisamani-plate-check-app-dcz42n.streamlit.app) | Anyone with a phone | Tap a face to score a dish and add an optional comment |
| [Big screen](https://mardanisamani-plate-check-app-dcz42n.streamlit.app/?view=screen) (`?view=screen`) | Everyone walking in | Live ranking, QR code and rotating comments |
| Owner (`?view=owner`) | The host, with a login | Read every comment, add dishes with photos, hide dishes, take comments off the screen |

## Scores

| 😖 1 | 😕 2 | 😐 3 | 🙂 4 | 😍 5 |
| --- | --- | --- | --- | --- |
| Never again | Meh | Not bad | Would eat again | Marry me |

Dishes are ranked by average score, with a small pull toward 3 so a single 5 can't beat many good scores.

The big screen also hands out titles:

- 👑 **King of the Table:** first place
- 🔥 **On Fire:** the most new scores in the last 5 minutes
- 🧊 **Left in the Cold:** the lowest-ranked dish with a score

## Comments

Guests are told where a comment can appear before they send it. Names are never shown.

- **4 or 5:** can appear in 😍 Happy plates on the big screen
- **1:** can appear in 😖 Roast corner on the big screen
- **2 or 3:** only the owner can read it

The big screen shows one comment at a time from each group and changes every 5 seconds.

## How it uses Supabase

- **Database:** Postgres stores the dishes, scores and comments. Row Level Security lets guests write only their own scores and lets only the owner change the menu. The public ranking comes from a database function that returns totals, never who voted for what.
- **Auth:** guests get an anonymous account the first time they score, so there is no sign-up. The owner logs in with email and password.
- **Storage:** dish photos live in a bucket that only the owner can upload to.

The app uses only the Supabase publishable key. The rules are enforced in the database, not just in the app. See [`schema.sql`](schema.sql).

The app itself is Python and [Streamlit](https://streamlit.io), in one file: [`app.py`](app.py). Screens refresh every 5 seconds.

## Run it yourself

1. Create a Supabase project and turn on **anonymous sign-ins** in the Auth settings.
2. Run [`schema.sql`](schema.sql) in the SQL Editor.
3. Create a user with an email and password, then make it the owner:

   ```sql
   insert into public.tonight_owners (user_id)
   select id from auth.users where email = 'you@example.com';
   ```

4. Create `.streamlit/secrets.toml`:

   ```toml
   SUPABASE_URL = "https://your-project.supabase.co"
   SUPABASE_PUBLISHABLE_KEY = "sb_publishable_..."
   ```

5. Install and start the app:

   ```bash
   pip install -r requirements.txt
   streamlit run app.py
   ```

6. Open `http://localhost:8501/?view=owner`, log in and add your menu.

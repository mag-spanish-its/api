# Spanish ITS: backend

FastAPI and Postgres, run with Docker. You can log in, get an exercise, answer it, get the next one and see your progress.

```
app/
  main.py        starts the API
  config.py      settings
  database.py    database connection
  logs.py        logging
  api/           HTTP endpoints
  access/        who is calling: access codes, login cookie, admin key
  domain/        what is taught, and the dictionary: tables and loaders
  learner/       what the learner knows: tables, mastery (BKT), reviews and words met
  pedagogy/      what to practise next
  generation/    makes the exercise for it, in one of several modes
  tutor/         the only part that knows the others: runs them in order and saves the result
  checking/      is the answer right
  explaining/    why it was wrong, in one of several modes
  llm/           the only part that calls AI models
llm.toml         which model does which job
migrations/      database changes, one file each
tests/
```

## Run
Start Docker Desktop, then run these from this folder:

| | |
|---|---|
| Start | `docker compose up --build` |
| Run the tests | `docker compose run --rm api python -m pytest` |
| Stop | `docker compose down` |
| Stop and delete the local database | `docker compose down -v` |

Test page: <http://localhost:8000/docs>. Code changes reload by themselves. After changing `requirements.txt`, start with `--build` again; after changing `.env`, run `docker compose up -d`, because a restart keeps the old values.

The tests use their own database, `its_test`, made from scratch on every run. They never touch the dev database.

## Access
There are no accounts. You create a learner with their email and send them their access code; they log in with it once per browser.

| Who | How they are recognised |
|---|---|
| Admin | `X-Admin-Key` header, compared with `ADMIN_KEY` in `.env`. Without `ADMIN_KEY` the admin endpoints are closed |
| Learner | `POST /login` with the code sets a cookie that lasts 90 days. Every browser has its own login; logging in again replaces the one of that browser |

Make the admin key once, with the backend running. Put the result in `.env` as `ADMIN_KEY=...`, on a line of its own, and run `docker compose up -d`:

`docker compose exec api python -c "import secrets; print(secrets.token_urlsafe(32))"`

- A code lasts 1 year from when it is made (`ACCESS_LASTS` in `app/access/codes.py`). Afterwards neither the code nor an open login works, but all data stays. To extend or end access, change `access_expires_at` with `PATCH /admin/learners/{learner_id}`; `active` there switches a learner off and on.
- Codes and cookies are stored only as hashes. A lost code cannot be looked up: make a new one with `POST /admin/learners/{learner_id}/code`.
- Never put the admin key in git, or in the code or storage of the frontend. Its Admin page asks for it and forgets it on reload.
- The email is in `app.learners` and nowhere else. Leave it out of logs, LLM prompts and research exports; use the learner id.
- Endpoints for learners take a `CurrentLearner` (`app/access/callers.py`) and never a learner id from the request. A test fails when an endpoint is left unprotected.

## Keeping learners apart
No learner may ever reach the data of another one. Two things make sure of it, each on its own:

1. **The code** takes the learner from the login cookie, never from the request, and filters every query by it.
2. **The database** only gives the API the rows of the learner it acts for (row-level security). A query with a forgotten filter gives nothing of others.

The API connects as `its_app`, a user that owns nothing and cannot get around this. At the start of every transaction it says who it acts for, in the setting `app.who` (`app/database.py`):

| `app.who` | Set by | Sees |
|---|---|---|
| empty | nobody, the default | no rows about learners |
| `login` | `POST /login`, and checking the cookie | learners and logins, nothing they did |
| a learner's id | `CurrentLearner` | only their rows |
| `everyone` | `require_admin` | everything |

- An answer, explanation, report or word cannot belong to another learner than its exercise: the database refuses it, also for its owner.
- `its_app` cannot change `attempts` and `evidence`, delete learners or `llm_calls`, or write to the domain model.
- **A new table about learners** needs `ENABLE ROW LEVEL SECURITY` and a policy in its migration, like in `keep_learners_apart`. A test fails without it.
- `tests/test_isolation.py` tries to get at the data of others in every way we could think of. All tests of endpoints run as `its_app` too.
- Migrations and loading the domain model connect as the owner, with `OWNER_DATABASE_URL`. On a server, give it only to those two and not to the API, and use other passwords than the ones in `docker-compose.yml`.
- This protects against our own mistakes. Somebody who can run any SQL as `its_app` could also set `app.who`, so never put text of others into SQL.
- **Not covered:** what a learner types goes to the model when it explains a mistake, without their name or id. Free models may keep it.

## Checking and mastery
**Checking** (`app/checking/check_answer.py`, `check-1`) compares one gap with its accepted answers and returns an `Assessment`:

| Field | |
|---|---|
| `verdict` | `right`, `wrong`, or `unsure`: typed, 5 or more words expected, and no match |
| `issues` | Small mistakes that do not change the verdict: `accent`, `enye` (n for ñ), `opening_mark` (missing ¿ or ¡) |
| `expected` | The accepted answer it was compared with |
| `checker` | The version that decided |

Capitals, spaces and punctuation are ignored. When the learner picks from choices, picking another choice is always wrong, also when only an accent is different. Later checkers (domain rules, language tools, an LLM) return the same `Assessment`.

**Mastery** (`app/learner/bkt.py`, `bkt-1`): every gap updates its own main concept, so one exercise can update several. `unsure` updates nothing, and issues do not matter. A concept is mastered at 0.95 or more, after at least 3 gaps in at least 2 different exercises.

## Choosing the next exercise
The **teacher** (`app/pedagogy/teacher.py`, `teacher-1`) decides what a learner does next and why. It does not pick the lines; that is the job of the generator. `choose()` gets the state of every tracked concept and returns a `Decision`. The first rule that fits wins:

1. **Recap** of up to 5 mastered concepts that are due for revision, the most overdue first. It waits until 3 are due or one is 2 days late, unless there is nothing else to do. Two other exercises come between recaps.
2. **New** concept, the next in the order of the domain model, while fewer than 3 are in progress.
3. **Practise** the concept in progress with the lowest mastery, but not the same one twice in a row.
4. The next section, when nothing is left to do in this one. A learner never goes back a section.

- After every 4 exercises about a concept without mastery, it rests for a week.
- `fill_with` lists other concepts for when there are fewer than 5 lines.
- A concept is **due** 2 days after it is mastered, then 7, 21 and 60 days after each right review (`app/learner/reviews.py`). A wrong answer starts again at 2 days; a right answer before the date changes nothing.

The **generator** makes the exercise for that decision. There are several, and the admin chooses one with the setting `exercise_mode`:

| Mode | Where the lines come from |
|---|---|
| `domain` | Our own lines, word for word (`app/generation/saved_lines.py`) |
| `llm` | A model that only gets the topic (`app/generation/llm_lines.py`) |
| `llm_examples` | The same, but the model also gets our explanation and up to 5 of our lines to imitate |

Change it with `PATCH /admin/settings` and `{"exercise_mode": "llm"}`. It counts from the next exercise on, without a restart; an open exercise stays. Every exercise saves the mode, the version of what really made it (`generator`) and the model call (`llm_call_id`).

- **Our lines step in** when a model does not answer or gives fewer than 3 usable lines. Then `mode` is `llm` and `generator` is `saved-2`. If there are no lines either, the answer is `503`.
- **Spelling and sound topics** always use our own lines, because models write nonsense about them.
- **Lines of a model** are only checked by simple rules: one gap, an answer, and nothing that gives it away. Whether the Spanish is right is not checked yet, so some mistakes reach the learner.
- **All generators give the same kind of `Line`** (`app/generation/lines.py`), which is saved with the exercise as it was shown. Showing, checking and mastery do not know where it came from.
- **Another mode** is a line in `app/generation/modes.py`. What a model is told is put together from blocks such as `explanation` and `examples`: `LlmLines("llm_rules-1", explanation, rules)`.

In the mode `domain`, `pick_lines()` returns 5 lines, or fewer when there are not enough. A line is one item of an exercise in the domain model:

- **New** and **practise:** lines about the concept, from as few exercises as possible, new lines first. Then it fills up with one line for each concept in `fill_with`, going round until there are 5.
- **Recap:** one line per concept, the one the learner saw longest ago or never, and then the same filling up.
- A line can come back after 14 days. In a recap also sooner, but not on the same day.
- An A1 concept can also have exercises for A2. They wait until the learner reaches the first section of A2.
- A hint is shown behind its gap: `___ (to be)`.
- `first_sections()` tells the teacher which concepts have free lines.

The lines can come from different exercises, so show the instruction **with each line**. `example` and `word_bank` are only in exercises made before 29 December 2026. The same input always gives the same exercise.

The **tutor** (`app/tutor/`) connects them. `next_exercise.py` is for `GET /exercises/next`: it loads the learner's state, asks the teacher, lets the generator of the chosen mode make the lines, and saves the result in `practice_exercises` and `practice_lines` with the reason and the versions that made it. Nothing is locked while a model writes, which takes 5 to 60 seconds with free models.

- A learner has at most one open exercise and gets the same one again until `finished_at` is set.
- `204` means there is nothing to do today.
- The response never contains the answers or `text_en`. The explanation is only there for a new concept.

`submit_answers.py` is for `POST /exercises/{exercise_id}/answers`, which takes all answers at once: one list per line, in the order shown, with one text per gap.

```json
{ "answers": [["yo", "me llamo"], ["eres"]] }
```

It checks every gap, saves the answers as typed (`attempts`), updates mastery for the main concept of every gap and saves each step (`evidence`), finishes the exercise, and returns what was right, the expected answers and the explanations. It is all saved together or not at all. Sending answers again returns the first result and changes nothing.

`GET /progress` shows the result: every tracked concept with its section, in the order they are taught, as `not_started`, `in_progress` or `mastered`, with a summary that also counts what is due for revision today.

- Only `app/learner/mastery.py` changes mastery and review dates, and only `app/learner/words.py` the words.
- `mastery` can be recalculated from `evidence`: `p_before` of every row is `p_after` of the one before it.
- `unsure` gaps and gaps that practise only vocabulary are saved but leave no evidence.

## Explaining a mistake
`POST /exercises/{exercise_id}/lines/{line}/explanation` says why the answer to a line was wrong. Lines are counted from 0. It works for lines with a gap that is not right, and only when the learner asks, so that a model is not called for nothing. The admin chooses how with the setting `explanation_mode` (`PATCH /admin/settings`):

| Mode | What the learner gets |
|---|---|
| `domain` | Our explanation of the topic, the same for every mistake with it |
| `llm` | A text by a model that only sees the line, the translation and both answers |
| `llm_domain` | The same, but the model also gets our explanation and our rules |

- It is saved in `explanations` with the mode, the version that made it (`explainer`) and the model call. Asking again gives the same text, also after the mode was changed.
- Our explanation steps in when a model does not deliver. Asking again then tries the model again.
- The modes are in `app/explaining/modes.py`, put together from blocks like those of the exercises.

## Reporting a problem
`POST /exercises/{exercise_id}/lines/{line}/reports` with `{"kind": "unfair", "comment": "..."}`, before or after answering. It does not change the result.

| `kind` | |
|---|---|
| `unclear` | I don't know what to write |
| `unfair` | My answer is right too |
| `mistake` | Something in the line is wrong |
| `explanation` | The explanation is wrong or does not help |
| `other` | Say it in the comment |

`GET /admin/reports` lists the open ones with everything needed to judge them: the line, its id in the domain model or the model that wrote it, the accepted answers, what the learner typed and the explanation they read. `PATCH /admin/reports/{id}` with `{"done": true}` takes one off the list. Problems of the domain data go to `domain/next-version.md` in the `its_app` repo.

## Checkpoints
The admin can save what a learner did and knows, and go back to it later: to try the same moment with another mode, or to start again. A checkpoint belongs to one learner and holds their rows of every table in `STATE` (`app/learner/checkpoints.py`), with their ids, as JSON in `app.checkpoints`.

| | |
|---|---|
| `GET /admin/learners/{id}/checkpoints` | The list, with how many open reports each one would remove |
| `POST /admin/learners/{id}/checkpoints` | Save, with `{"name": "First week"}` |
| `POST /admin/checkpoints/{id}/load` | Replace what the learner did and knows by it |
| `POST /admin/learners/{id}/start-over` | Remove everything they did |
| `DELETE /admin/checkpoints/{id}` | Delete it for good |

- Loading and starting over first save what is there, as one automatic checkpoint per learner. So one wrong click can be undone.
- They happen completely or not at all, and never change the learner, their logins, the settings or `llm_calls`.
- Dates stay as they were: after loading an old checkpoint, everything that was due since then is due now.
- **A new table about learners** has to go into `STATE`. A test fails when it is missing. A new column that may not be empty makes older checkpoints unloadable; loading one then answers `409` and changes nothing.
- This is the only thing that removes answers. Do not use it on learners who take part in a study.

## Words
Every item of the domain lists the vocabulary words in it (`item_words`). When a learner answers an exercise, all words in its lines count as **met**, whether the answers were right or wrong. `learner_words` saves for each word in which exercise it came first, when it was first and last met, and in how many lines (`times_met`). It can be recalculated from `attempts`.

- The result of an exercise lists its `new_words`; `GET /words` lists all words met, and `GET /progress` counts them.
- **Met does not mean known.** Knowing needs evidence of its own, for example writing the word from its English meaning. That is not tracked yet.

## AI models
All calls go through [OpenRouter](https://openrouter.ai) with one function, `ask()` in `app/llm/ask.py`. `generate_exercise` and `explain_mistake` are used, `check_answer` is not yet.

1. Make a key with a spending limit at <https://openrouter.ai/keys> and add it to `.env` as `OPENROUTER_API_KEY=...`
2. Run `docker compose up -d`, because a restart keeps the old values.

**Models** are chosen per task in `llm.toml`, all free for now. A change counts from the next call on. Free models have a limit for all learners together: 20 requests a minute, and 50 a day, or 1,000 once you have ever bought 10 credits.

```python
answer, call_id = await ask(session, "generate_exercise", instructions, prompt, NewLines,
                            prompt_version="llm-1", learner_id=learner_id)
```

- The answer is a Pydantic object of the given class. An answer in the wrong form is asked for again once.
- `NoAnswer` means that there is none: no key, no credits, too slow, or twice in the wrong form. Always have something else ready.
- Commit before you call it. `ask()` refuses to run in an open transaction, because nothing may stay locked while a model thinks.
- **Never put a name, email or learner id in a prompt.** `learner_id` is only saved, not sent. Free models may keep what we send and train on it.
- Tests never call a real model; the fixture `openrouter` is a fake one.

**Usage:** every call is a row in `app.llm_calls`, also a failed one: learner, task, prompt version, model, everything sent and received, tokens, cost in dollars and time. What every learner used today:

```sql
SELECT learner_id, count(*), sum(cost) FROM app.llm_calls WHERE created_at >= current_date GROUP BY learner_id;
```

## Logging
Follow the log with `docker compose logs -f api`. One request looks like this; search for its id to see only its lines:

```
13:00:37 [info     ] logged_in           learner=1 request=a92c0299c696
13:00:37 [info     ] request_finished    method=POST path=/login status=200 ms=12.9 learner=1 request=a92c0299c696
```

In code:

```python
log = structlog.get_logger()
log.info("words_met", words=12, new=3)
```

Rules:
1. **Events, not sentences.** The name is what happened, in the past tense (`exercise_answered`). Everything else is a field.
2. **Don't add the request or learner id.** Every line gets them by itself. Only admin endpoints pass `learner=`, because there the caller is not the learner.
3. **Levels:** `info` = something normal happened. `warning` = odd but handled, such as a refused login. `error` = broken, someone has to fix it.
4. **Don't catch an error just to log it.** An uncaught error is logged in full as `request_failed`, and the caller gets a 500 with the `request_id`. It is also in the `X-Request-ID` header of every answer.
5. **Never log** access codes, cookies, keys, emails or request bodies. The row that Postgres quotes in an error is hidden too. Fields with such names are hidden as a safety net, and `tests/test_logs.py` checks the login and admin endpoints.
6. **Logs are for finding problems and get deleted.** What the thesis needs (answers, mastery changes, LLM calls) goes in the database.

`LOG_JSON=false` gives the coloured lines of local development. Without it every line is JSON, for tools on a server. There, limit the size of Docker's log files too.

## Database
Tables are Python classes: `app/domain/tables.py` and `app/domain/dictionary.py` (schema `domain`), `app/learner/tables.py`, `app/llm/tables.py` and `app/tutor/settings.py` (schema `app`). [Alembic](https://alembic.sqlalchemy.org) turns changes to them into migrations.

To fill the `domain` tables, or update them after editing the JSON, with the backend running:

`docker compose exec api python -m app.domain.load /textbooks/spanish-a1-v3.json`

`/textbooks` is the `domain/staging/` folder of the `its_app` repo, so this works only when this repo is its `backend/` submodule. Don't edit `domain` tables by hand: the next load overwrites them.

Everything in the file is in the tables, under the same names, except `verbs`: their forms are in the dictionary. There is one domain model at a time, and a load replaces it:

- Exercises, items and word groups are made new. Each practised line keeps its own copy, so nothing refers to them.
- Concepts and words that are no longer in the file stay, with `active = false`, because mastery and words met refer to them.
- `domain.versions` lists every file that was loaded. `practice_exercises.domain_version` is its hash.

### Dictionary
Every Spanish word from Wiktionary, to look up: `app/domain/dictionary.py`. It only explains words and is apart from what is taught. Why it is built like this is in `domain/dictionary.md` of the `its_app` repo.

1. Download the [Spanish file of kaikki.org](https://kaikki.org/dictionary/Spanish/kaikki.org-dictionary-Spanish.jsonl) (1.1 GB) to `raw/kaikki/` in the `its_app` repo.
2. `docker compose exec api python -m app.domain.load_dictionary /kaikki/kaikki.org-dictionary-Spanish.jsonl`

Every line of an exercise comes with the translations of its single words (`words`), to show when the learner points at one: `app/domain/hover.py`.

Learners look words up with two endpoints. Neither saves anything:

| | |
|---|---|
| `GET /dictionary?q=quier` | Search by the beginning of a Spanish word or form, or by a whole English meaning. The best first, at most 20 |
| `GET /dictionary/{entry_id}?form=quiero` | Everything about a word, and which form of it `quiero` is |

While a learner has an open exercise, `app/tutor/open_answers.py` **locks** the words of its answers: search leaves them out (`left_out`), and the entry comes without its forms and examples (`locked`).

The load replaces the whole dictionary. It is only needed once, or after changing how it is read. Loading the domain model links our words to it again by itself.

To look at the data: <http://localhost:8080/?pgsql=db&username=its&db=its&ns=domain>, password `its`. Switch between `domain` and `app` in the menu on the left.

To change a table while the backend is running:
1. Edit the class.
2. Write the migration: `docker compose exec api alembic revision --autogenerate -m "add email to learners"`
3. Read the new file in `migrations/versions/`. A renamed column shows up as one dropped and one added, which loses its data, so fix that by hand.
4. Apply it: `docker compose exec api alembic upgrade head`. This also happens every time the backend starts.

Never edit a migration that has already been pushed; add a new one.

This repo is public: never add textbook content here, not even in tests.

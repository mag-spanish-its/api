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
  domain/        what is taught: tables and the loader for the textbook JSON
  learner/       what the learner knows: tables, mastery (BKT), reviews and words met
  pedagogy/      what to practise next
  generation/    makes the exercise for it
  tutor/         the only part that knows the others: runs them in order and saves the result
  checking/      is the answer right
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
| Learner | `POST /login` with the code sets a cookie that lasts 90 days |

Make the admin key once, in PowerShell with the backend running (this overwrites `.env`), then restart with `docker compose up -d`:

`"ADMIN_KEY=$(docker compose exec -T api python -c 'import secrets; print(secrets.token_urlsafe(32))')" | Out-File .env -Encoding ascii`

- A code lasts 1 year from when it is made (`ACCESS_LASTS` in `app/access/codes.py`). Afterwards neither the code nor an open login works, but all data stays. To extend or end access, change `access_expires_at` with `PATCH /admin/learners/{learner_id}`; `active` there switches a learner off and on.
- Codes and cookies are stored only as hashes. A lost code cannot be looked up: make a new one with `POST /admin/learners/{learner_id}/code`.
- Never put the admin key in the frontend or in git.
- The email is in `app.learners` and nowhere else. Leave it out of logs, LLM prompts and research exports; use the learner id.
- Endpoints for learners take a `CurrentLearner` (`app/access/callers.py`) and never a learner id from the request. A test fails when an endpoint is left unprotected.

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
2. **New** concept, the next in the book, while fewer than 3 are in progress.
3. **Practise** the concept in progress with the lowest mastery, but not the same one twice in a row.
4. The next lesson, when nothing is left to do in this one. A learner never goes back a lesson.

- After every 4 exercises about a concept without mastery, it rests for a week.
- `fill_with` lists other concepts for when there are fewer than 5 lines.
- A concept is **due** 2 days after it is mastered, then 7, 21 and 60 days after each right review (`app/learner/reviews.py`). A wrong answer starts again at 2 days; a right answer before the date changes nothing.

The **generator** (`app/generation/saved_lines.py`, `saved-1`) makes the exercise for that decision out of saved lines, word for word. A line is one item of a book exercise. `pick_lines()` returns 5 of them, or fewer when there are not enough:

- **New** and **practise:** lines about the concept, from as few book exercises as possible, new lines first. Then it fills up with one line for each concept in `fill_with`, going round until there are 5.
- **Recap:** one line per concept, the one the learner saw longest ago or never, and then the same filling up.
- A line can come back after 14 days. In a recap also sooner, but not on the same day.
- End-of-unit tests are kept for recaps and for filling up as long as possible.
- `first_lessons()` tells the teacher which concepts have free lines.

The lines can come from different book exercises, so show the instruction, example and word bank **with each line**. The same input always gives the same exercise. A later generator that writes new lines takes the same `Decision`.

The **tutor** (`app/tutor/`) connects them. `next_exercise.py` is for `GET /exercises/next`: it loads the learner's state, asks the teacher, lets the generator pick the lines, and saves the result in `practice_exercises` and `practice_lines` with the reason and the versions that made it.

- A learner has at most one open exercise and gets the same one again until `finished_at` is set.
- `204` means there is nothing to do today.
- The response never contains the answers or `text_en`. The explanation is only there for a new concept.

`submit_answers.py` is for `POST /exercises/{exercise_id}/answers`, which takes all answers at once: one list per line, in the order shown, with one text per gap.

```json
{ "answers": [["yo", "me llamo"], ["eres"]] }
```

It checks every gap, saves the answers as typed (`attempts`), updates mastery for the main concept of every gap and saves each step (`evidence`), finishes the exercise, and returns what was right, the expected answers and the explanations. It is all saved together or not at all. Sending answers again returns the first result and changes nothing.

`GET /progress` shows the result: every tracked concept in book order as `not_started`, `in_progress` or `mastered`, with a summary that also counts what is due for revision today.

- Only `app/learner/mastery.py` changes mastery and review dates, and only `app/learner/words.py` the words.
- `mastery` can be recalculated from `evidence`: `p_before` of every row is `p_after` of the one before it.
- `unsure` gaps and gaps that practise only vocabulary are saved but leave no evidence.

## Words
Every item of the domain lists the vocabulary words in it (`item_words`). When a learner answers an exercise, all words in its lines count as **met**, whether the answers were right or wrong. `learner_words` saves for each word in which exercise it came first, when it was first and last met, and in how many lines (`times_met`). It can be recalculated from `attempts`.

- The result of an exercise lists its `new_words`; `GET /words` lists all words met, and `GET /progress` counts them.
- **Met does not mean known.** Knowing needs evidence of its own, for example writing the word from its English meaning. That is not tracked yet.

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
Tables are Python classes: `app/domain/tables.py` (schema `domain`) and `app/learner/tables.py` (schema `app`). [Alembic](https://alembic.sqlalchemy.org) turns changes to them into migrations.

To fill the `domain` tables, or update them after editing the JSON, with the backend running:

`docker compose exec api python -m app.domain.load /textbooks/diverso1-enhanced.json`

`/textbooks` is the `domain/staging/` folder of the `its_app` repo, so this works only when this repo is its `backend/` submodule. Don't edit `domain` tables by hand: the next load overwrites them.

To look at the data: <http://localhost:8080/?pgsql=db&username=its&db=its&ns=domain>, password `its`. Switch between `domain` and `app` in the menu on the left.

To change a table while the backend is running:
1. Edit the class.
2. Write the migration: `docker compose exec api alembic revision --autogenerate -m "add email to learners"`
3. Read the new file in `migrations/versions/`. A renamed column shows up as one dropped and one added, which loses its data, so fix that by hand.
4. Apply it: `docker compose exec api alembic upgrade head`. This also happens every time the backend starts.

Never edit a migration that has already been pushed; add a new one.

This repo is public: never add textbook content here, not even in tests.

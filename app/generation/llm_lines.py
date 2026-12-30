"""Lets a model write new lines. What it is told is put together from blocks: functions that each add a part to the prompt."""

import random
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.tables import Concept, Word
from app.generation.lines import LINES, Line, Made, Situation, from_domain
from app.llm.ask import NoAnswer, ask
from app.pedagogy.teacher import Decision

ENOUGH = 3  # usable lines; with fewer we do not use the answer
EXAMPLES = 5  # lines to imitate, shared by all topics
ONLY_OUR_LINES = "pronunciation"  # models write nonsense about spelling and sounds

INSTRUCTIONS = """\
You write gap-fill exercises for a beginner (level A1) who learns the Spanish of Spain.

Every line is one short, natural Spanish sentence with one gap:
- Write the gap as ___ and leave the hint out of the sentence.
- The gap must test the topic: whoever has not learned the topic gets it wrong.
- Use 4 to 12 words, only very common ones, and no grammar that is harder than the topic.
- Sentence and hint together must allow only one answer. If another answer is just as correct, list it too.
- The learner sees the hint in brackets after the gap. If the learner has to choose the right word, the hint is its meaning
  in English, because Spanish would give it away: "El libro ___ aquí." with the hint "is" and the answer "está".
  If the learner has to make a form, the hint is the basic form: "Yo ___ en Madrid." with "vivir" and the answer "vivo".
- The answer must not be in the hint or in the rest of the sentence.
- Make all lines different: other people, other words, other situations.
- dictionary_forms has every noun, verb, adjective and adverb of the whole sentence, also those outside the gap.

An example for the topic "Possessives: my, your, his/her":
{"topic": 1, "sentence": "___ hermanas viven en casas nuevas.", "hint": "my", "answers": ["Mis"],
 "translation": "My sisters live in new houses.", "dictionary_forms": ["hermano", "vivir", "casa", "nuevo"]}"""


class NewLine(BaseModel):
    topic: int = Field(description="The number of the topic")
    sentence: str = Field(description="The Spanish sentence with ___ in it once, without the hint")
    hint: str
    answers: list[str] = Field(description="What belongs in the gap: usually one, more only if each is fully correct")
    translation: str = Field(description="The complete sentence in English")
    dictionary_forms: list[str]


class NewLines(BaseModel):
    lines: list[NewLine]


type Block = Callable[[AsyncSession, Sequence[Concept], Situation], Awaitable[str]]


async def explanation(session: AsyncSession, topics: Sequence[Concept], situation: Situation) -> str:
    return "What the learner has read about it:\n" + "\n".join(f"- {topic.title}: {topic.explanation_en}" for topic in topics)


async def examples(session: AsyncSession, topics: Sequence[Concept], situation: Situation) -> str:
    """Our own lines about the same topics. Whole sentences with one gap if there are any."""
    chosen = []
    for topic in topics:
        lines = await from_domain(session, [line.id for line in situation.saved if topic.id in line.concept_ids])
        sentences = [line for line in lines
                     if line.type != "write" and line.text.count("___") == 1 and len(line.text.split()) > 4] or lines
        chosen += random.sample(sentences, min(len(sentences), max(1, EXAMPLES // len(topics))))
    if not chosen:
        return ""
    return "Example lines. Make new ones of the same kind and difficulty, but do not copy them:\n" + "\n".join(
        f"- {line.text} Answer: {' | '.join(answers[0] for answers in line.answers)}"
        + (f" (chosen from: {', '.join(line.choices)})" if line.choices else "") for line in chosen)


class LlmLines:
    """A mode: these blocks, in this order, after the topics. Change the version when anything the model is told changes."""

    def __init__(self, version: str, *blocks: Block) -> None:
        self.version = version
        self.blocks = blocks

    def first_sections(self, situation: Situation) -> Mapping[str, int]:
        return situation.sections  # a model can write about every topic as soon as it is taught

    async def make(self, session: AsyncSession, decision: Decision, situation: Situation) -> Made | None:
        wanted = topics_of_lines(decision)
        rows = {row.id: row for row in await session.scalars(select(Concept).where(Concept.id.in_(wanted)))}
        topics = [rows[id] for id in dict.fromkeys(wanted)]
        if any(topic.kind == ONLY_OUR_LINES for topic in topics):
            return None
        parts = ["Topics:\n" + "\n".join(
            f"{number}. {topic.title} ({topic.title_en}): {wanted.count(topic.id)} lines" for number, topic in enumerate(topics, 1))]
        parts += [await block(session, topics, situation) for block in self.blocks]
        if situation.written:
            parts.append("The learner already had these sentences, so write other ones:\n"
                         + "\n".join(f"- {sentence}" for sentence in situation.written))
        word_ids = await known_words(session)

        await session.commit()  # nothing may stay locked while the model thinks
        try:
            answer, call_id = await ask(session, "generate_exercise", INSTRUCTIONS, "\n\n".join(filter(None, parts)), NewLines,
                                        prompt_version=self.version, learner_id=situation.learner_id)
        except NoAnswer:
            return None
        lines = usable(answer.lines, wanted, situation.written, word_ids)
        return Made(lines, self.version, call_id) if len(lines) >= min(ENOUGH, len(wanted)) else None


def topics_of_lines(decision: Decision) -> list[str]:
    """The concept of every line. A recap has one line for each concept and is then filled up."""
    if decision.kind == "recap":
        return [*decision.concept_ids, *decision.fill_with][:LINES]
    return [decision.concept_ids[0]] * LINES


def usable(new_lines: Sequence[NewLine], wanted: Sequence[str], written: Sequence[str], word_ids: Mapping[str, str]) -> list[Line]:
    """The lines that a learner can answer, in our own format. The others are left out."""
    topics = dict(enumerate(dict.fromkeys(wanted), 1))
    lines: dict[str, Line] = {}
    for new in new_lines:
        concept_id = wanted[0] if len(topics) == 1 else topics.get(new.topic)
        sentence = re.sub(r"_{2,}(\s*[(\[][^)\]]*[)\]])?", "___", new.sentence).strip()  # some put the hint in it all the same
        hint = re.sub(r"\s*\((.*)$", r", \1", new.hint.strip(" ()"))  # you (informal) -> you, informal
        answers = [answer.strip() for answer in new.answers if answer.strip()]
        text = sentence.replace("___", f"___ ({hint})") if hint else sentence
        gives_it_away = hint.lower() in [answer.lower() for answer in answers]
        repeats = long_words(sentence) & long_words(" ".join([hint, *answers]))  # A mí me ___ (bailar) bailar.
        if sentence.count("___") != 1 or not answers or gives_it_away or repeats or not concept_id or text in written:
            continue
        in_sentence = re.findall(r"\w+", sentence.replace("___", answers[0]).lower())  # models forget some of the others
        words = {*map(plain, new.dictionary_forms), *in_sentence}
        lines[text] = Line(
            type="fill", instruction="Completa la frase.", instruction_en="Complete the sentence.",
            text=text, text_en=new.translation, answers=[answers], concept_ids=[concept_id],
            word_ids=sorted(word_ids[word] for word in words & word_ids.keys()))
    return list(lines.values())[:len(wanted)]


async def known_words(session: AsyncSession) -> dict[str, str]:
    """The ids of the vocabulary words by how they are written. Without those that look the same: la cocina is two words."""
    words = [(plain(es), id) for id, es in await session.execute(select(Word.id, Word.es).where(Word.active))]
    counts = Counter(word for word, _ in words)
    return {word: id for word, id in words if counts[word] == 1}


def long_words(text: str) -> set[str]:
    """Short ones may repeat: la madre de la chica."""
    return {word for word in re.findall(r"\w+", text.lower()) if len(word) > 3}


def plain(word: str) -> str:
    """la mesa -> mesa, alemán/-ana -> alemán"""
    return re.sub(r"^(el/la|el|la|los|las) |[/(].*$", "", word.strip().lower())

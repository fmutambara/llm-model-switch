"""Hides keys, passwords, names and other personal data from the models. LiteLLM loads this from config.yaml.

The library Betterleaks finds keys and passwords. The library spaCy finds the rest: people's names with its language
model, and addresses, birth dates, ID and bank numbers with the word patterns below.
"""
import asyncio
import re
from bisect import bisect_left
from functools import lru_cache

import spacy
from betterleaks_sdk import create_scanner
from litellm.integrations.custom_guardrail import CustomGuardrail
from spacy.matcher import Matcher
from spacy.tokenizer import Tokenizer

find_people = spacy.load("en_core_web_sm", disable=["parser", "lemmatizer", "attribute_ruler", "tagger"])
find_secrets = create_scanner(allow_signatures=[], max_input_bytes=64 * 1024 * 1024)  # works offline, sends nothing


# Keys and passwords

# Betterleaks also finds code such as password=password, bytes or get_password(). Real keys and passwords nearly always have a digit
CODE = re.compile(r"\D*|\{.*|\$.*|[a-z_.]+[(\[].*", re.DOTALL)


def secrets(text):
    data = text.encode()  # Betterleaks counts in bytes
    for span in find_secrets.scan_spans(data.decode()):
        secret = data[span.start:span.end].decode()
        if not CODE.fullmatch(secret):
            start = len(data[:span.start].decode())
            yield start, start + len(secret), "SECRET"


# Addresses, birth dates, ID and bank numbers

def word(pattern, times="1"):
    return {"TEXT": {"REGEX": f"^(?:{pattern})$"}, "OP": f"{{{times}}}"}


def words(*options, times="1"):
    return {"LOWER": {"IN": options}, "OP": f"{{{times}}}"}


DAY, DASH = r"\d{1,2}", word("[-/.]")
MONTH = word("(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*")
PATTERNS = {
    "ADDRESS": [
        [word(r"\d{1,5}[A-Za-z]?"), word("[A-Z][a-z]+", "1,3"),
         word("Street|Road|Avenue|Lane|Drive|Close|Court|Crescent|Gardens|Terrace|Boulevard|St|Rd|Ave|Blvd")],
        [word(r"[A-Z]{1,2}\d[A-Z\d]?"), word(r"\d[ABD-HJLNP-UW-Z]{2}")],  # UK postcode
    ],
    "ID_NUMBER": [
        [word(r"(?!000|666|9)\d{3}"), word("-"), word(r"(?!00)\d\d"), word("-"), word(r"(?!0000)\d{4}")],  # US social security
        [word(r"[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\d{6}[A-D]")],  # UK National Insurance
        [word("[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]"), word(r"\d\d", "3"), word("[A-D]")],
    ],
    "BANK": [
        [word(r"\d{15,16}")], [word(r"\d{4}", "4")], [word(r"\d{4}"), word(r"\d{6}"), word(r"\d{5}")],  # cards
        [word(r"\d{4}"), word("-"), word(r"\d{4}"), word("-"), word(r"\d{4}"), word("-"), word(r"\d{4}")],
        [word(r"[A-Z]{2}\d\d[A-Z\d]{11,30}")], [word(r"[A-Z]{2}\d\d"), word(r"[A-Z\d]{4}", "2,7"), word(r"[A-Z\d]{1,3}", "0,1")],  # IBAN
    ],
    # These two only count after one of the labels below
    "DATE": [
        [word(r"\d{4}"), DASH, word(DAY), DASH, word(DAY + r"(?:T\d\d)?")], [word(DAY), DASH, word(DAY), DASH, word(r"\d\d|\d{4}")],
        [word(DAY + "(?:st|nd|rd|th)?"), MONTH, word(",", "0,1"), word(r"\d{4}")],
        [MONTH, word(DAY + "(?:st|nd|rd|th)?"), word(",", "0,1"), word(r"\d{4}")],
    ],
    "NUMBER": [[word("[A-Z]{1,3}", "0,1"), word(r"[A-Za-z]*\d[A-Za-z\d]*", "1,6")],
               [word(r"[A-Za-z]*\d[A-Za-z\d]*"), word("-"), word(r"\w*\d\w*"), word("-", "0,1"), word(r"\w*\d\w*", "0,1")]],
    "DATE label": [[words("dob", "born", "birthday", "birthdate", "dateofbirth")], [words("birth"), word("[-_]", "0,1"), words("date", "day", times="0,1")]],
    "NUMBER label": [
        [*label, word("[-_]", "0,1"), words("no", "num", "number", times="0,1")] for label in (
            [words("passport", "nhs", "ssn", "passportnumber", "nhsnumber", "nationalinsurancenumber", "nationalid", "taxid")],
            [words("national", "tax", "id", "driving"), word("[-_]", "0,1"), words("id", "insurance", "card", "licence", "license")],
        )
    ],
}
BETWEEN = re.compile(r"""[\s"'\\:=,.]{0,8}(?:(?:is|on)\s)?""")  # what can stand between a label and its value
symbol = r"[^\w\s]|_"
split_words = Tokenizer(find_people.vocab, prefix_search=re.compile(f"^(?:{symbol})").search, suffix_search=re.compile(f"(?:{symbol})$").search,
                        infix_finditer=re.compile(symbol).finditer)
matcher = Matcher(find_people.vocab)
for kind, patterns in PATTERNS.items():
    matcher.add(kind, patterns)


def is_bank_number(number):
    """Card and account numbers have check digits, so most other numbers are recognized as wrong."""
    number = re.sub(r"[ -]", "", number)
    if number[0].isalpha():
        return int("".join(str(int(c, 36)) for c in number[4:] + number[:4])) % 97 == 1
    doubled = "".join(str(int(digit) * (1 + i % 2)) for i, digit in enumerate(reversed(number)))
    return re.match("4|5[1-5]|2[2-7]|3[47]|6011|65", number) and sum(map(int, doubled)) % 10 == 0


@lru_cache(maxsize=50_000)  # every request repeats the whole chat
def personal_data(line):
    doc = split_words(line)
    found = {}
    for kind, start, end in matcher(doc):
        span = doc[start:end]
        found.setdefault(doc.vocab.strings[kind], []).append((span.start_char, span.end_char))
    result = [(*span, "ADDRESS") for span in found.get("ADDRESS", [])]
    for kind in ("ID_NUMBER", "BANK"):
        for start, end in found.get(kind, []):
            part_of_more = re.search(r"[-_./]$", line[:start][-1:]) or re.match(r"[-_/]|\.\d", line[end:end + 2])
            if not part_of_more and (kind != "BANK" or is_bank_number(line[start:end])):
                result.append((start, end, kind))
    for value, kind in (("DATE", "DATE_OF_BIRTH"), ("NUMBER", "ID_NUMBER")):
        for _, label_end in found.get(f"{value} label", []):
            for start, end in found.get(value, []):
                long_enough = value == "DATE" or sum(map(str.isalnum, line[start:end])) >= 6
                if start >= label_end and long_enough and BETWEEN.fullmatch(line, label_end, start):
                    result.append((start, end, kind))
    return result


# People's names

UPPER, LOWER = "A-ZÀ-ÖØ-Þ", "a-zß-öø-ÿ"
WORD = rf"(?:[{UPPER}][{LOWER}]+(?:['’-][{UPPER}]?[{LOWER}]+)*|[{UPPER}]['’][{UPPER}][{LOWER}]+|[{UPPER}]\.)"
FULL_NAME = re.compile(rf"(?<!\w){WORD}(?: (?:{WORD}|van|de|der|den|von|bin|al|el)){{0,3}} {WORD}(?![{LOWER}\w])")
# spaCy takes titles such as "Redis Cache" for names, so a name with one of these words is not hidden
NOT_A_NAME = re.compile(r"\b(?:" + "|".join("""
    Access Account Action Add Admin Agent Anthropic Api App Array Azure Bearer Blob Block Bucket Bug Build Button Cach(?:e|ing) Change Char Chat Check
    Class Client Cloud Cluster Code Column Command Config Connection Container Content Context Convert Copilot Copy Create Custom Cyrillic
    Dashboard Data Database Default Delete Deploy Docker Document Edit Email Endpoint Engine Entry Environment Error Event Example Exception Export Fable False
    Feature Field File Filter Fix Folder Format Function Gateway Gemini Generate Generating Get Git Github Google Greek Group Haiku Handler Header Hook Http
    Image Import Index Input Install Interface Issue Item Json Key Label Language Latin Letter Library Line Linear Link Linux List Load Logging Login Log
    Manager Markup Memory Menu Message Method Microsoft Mode Model Module Name Network New None Not Note Null Number Object Open Option Opus Output Package Page
    Parameter Path Pattern Plugin Policy Preview Prompt Property Provider Proxy Python Query Queue Quick Read Redis Request Response Returns? Role Router Run Save
    Schema Script Search Section Security Server Service Session Set Setting Setup Sign Skill Small Sonnet Source Spec Standard Start State Status Step Storage
    Stream String Studio Style System Tab Table Tag Task Team Template Test Text Tier Time Title Token Tool True Type Unicode Update Upload Url Usage Use
    User Value Vector Version View Web Window Workflow Workspace Write Yaml Zone
""".split()) + r")(?:s|es)?\b")
CONTEXT = 150  # characters around a possible name that spaCy gets to see


@lru_cache(maxsize=50_000)
def people_in(line):
    names = (person.text.strip() for person in find_people(line).ents if person.label_ == "PERSON")
    return {name for name in names if FULL_NAME.fullmatch(name) and not NOT_A_NAME.search(name)}


def people(text):
    for match in FULL_NAME.finditer(text):
        start = max(text.rfind("\n", 0, match.start()) + 1, match.start() - CONTEXT)
        end = text.find("\n", match.end())
        yield from people_in(text[start:min(end if end >= 0 else len(text), match.end() + CONTEXT)])


# Email addresses

# Not git@github.com:me/repo.git, and not npm packages such as passport@0.7.0: the last part must be letters
EMAIL = re.compile(r"\b(?!git@)[\w.+-]+@(?:[\w-]+\.)+[A-Za-z]{2,}\b")


# All together

ESCAPED = re.compile(r"""\\([\\"'nrt])""")


def readable(text):
    """Commands are sent as JSON, where a new line is written as \\n. This gives normal text of the same length."""
    text = re.sub("[\ud800-\udfff]", "?", text)  # half an emoji, which the libraries refuse
    return ESCAPED.sub(lambda match: " " + {"n": "\n", "r": "\r", "t": "\t"}.get(match[1], match[1]), text)


def replace(text, plain, found):
    escapes = [match.span() for match in re.finditer(r"\\(?:u[0-9a-fA-F]{4}|.)", text)] if found else []

    def whole(position, side):
        """Never cut \\n or \\u00e9 in half: the command would be broken."""
        i = bisect_left(escapes, (position,)) - 1
        return escapes[i][side] if i >= 0 and position < escapes[i][1] else position

    result, position = [], 0
    for start, end, kind in sorted(found, key=lambda item: (item[0], -item[1])):
        value = plain[start:end]
        start += len(value) - len(value.lstrip(" \n\r\t\"'"))
        end -= len(value) - len(value.rstrip(" \n\r\t\"'"))
        if start >= end:
            continue
        start, end = whole(start, 0), whole(end, 1)
        if start >= position:
            result += text[position:start], f"[{kind}_REDACTED]"
        position = max(position, end)
    return "".join(result) + text[position:]


def hide(texts):
    plain = [readable(text) for text in texts]
    names = sorted({name for text in plain for name in people(text)}, key=len, reverse=True)
    names = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, names))})(?!\w)") if names else None
    result = []
    for text, readable_text in zip(texts, plain):
        found = list(secrets(readable_text))
        # A password in postgresql://me:password@host looks like the start of an address, but is already found
        found += [(*match.span(), "EMAIL") for match in EMAIL.finditer(readable_text)
                  if not any(start < match.end() and match.start() < end for start, end, _ in found)]
        position = 0
        for line in readable_text.split("\n"):
            if re.search(r"\d", line):
                found += [(position + start, position + end, kind) for start, end, kind in personal_data(line)]
            position += len(line) + 1
        if names:
            found += [(*match.span(), "NAME") for match in names.finditer(readable_text)]
        result.append(replace(text, readable_text, found))
    return result


class HideSensitiveData(CustomGuardrail):
    async def apply_guardrail(self, inputs, request_data, input_type, logging_obj=None):
        if input_type == "request":
            texts, calls = inputs.get("texts") or [], inputs.get("tool_calls") or []
            commands = [call["function"] if isinstance(call, dict) else call.function for call in calls]
            commands = [command for command in commands if command.get("arguments")]
            hidden = await asyncio.to_thread(hide, texts + [command["arguments"] for command in commands])
            if texts:
                inputs["texts"] = hidden[:len(texts)]
            for command, arguments in zip(commands, hidden[len(texts):]):
                command["arguments"] = arguments
        return inputs

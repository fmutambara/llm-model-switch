"""litellm-config/hide_sensitive_data.py: keys and personal data are hidden, and code is left alone."""
import asyncio
import json
import random
import string
import sys

import pytest
import yaml
from conftest import REPO

sys.path.insert(0, str(REPO / "litellm-config"))
from hide_sensitive_data import HideSensitiveData, hide  # noqa: E402

NAME, SECRET, ADDRESS, BIRTH, ID, BANK, EMAIL = (f"[{kind}_REDACTED]" for kind in ("NAME", "SECRET", "ADDRESS", "DATE_OF_BIRTH", "ID_NUMBER", "BANK", "EMAIL"))
LETTERS, DIGITS, HEX = string.ascii_letters + string.digits, string.digits, "0123456789abcdef"


def fake(length, characters=LETTERS):
    return "".join(random.Random(length).choices(characters, k=length))


# Made here, because GitHub refuses files with text that looks like a key
KEYS = {
    "openrouter": "sk-or-v1-" + fake(64, HEX), "anthropic": f"sk-ant-api03-{fake(93)}AA", "openai": f"sk-proj-{fake(74)}T3BlbkFJ{fake(74)}",
    "gemini": "AIza" + fake(35), "aws": "AKIA" + fake(16, string.ascii_uppercase + "234567"), "slack": f"xoxb-{fake(12, DIGITS)}-{fake(12, DIGITS)}-{fake(24)}",
    "github": "ghp_" + fake(36), "github login": "gho_" + fake(36), "github fine-grained": f"github_pat_{fake(22)}_{fake(59)}",
    "private key": "\n".join(["-----BEGIN OPENSSH PRIVATE KEY-----", *[fake(70)] * 5, "-----END OPENSSH PRIVATE KEY-----"]),
}


def test_on_for_every_chat():
    guardrail, = yaml.safe_load((REPO / "litellm-config/config.example.yaml").read_text())["guardrails"]
    assert guardrail["litellm_params"] == {"guardrail": "hide_sensitive_data.HideSensitiveData", "mode": "pre_call", "default_on": True}


@pytest.mark.parametrize("key", KEYS.values(), ids=KEYS)
def test_keys_are_hidden(key):
    for text in ("{}", "use {} please", "MY_KEY={}\nX=1", 'key: "{}"', "one\n{}\ntwo"):
        assert hide([text.format(key)]) == [text.format(SECRET)]
        command = hide([json.dumps({"content": text.format(key)})])[0]
        assert json.loads(command) == {"content": text.format(SECRET)}


@pytest.mark.parametrize("text", [
    "DB_PASSWORD={}", "password = '{}'", "LITELLM_MASTER_KEY=sk-{}", "DATABASE_URL=postgresql://me:{}@db.acme.io/main",
])
def test_passwords_are_hidden(text):
    hidden = hide([text.format(fake(16))])[0]
    assert fake(16) not in hidden and SECRET in hidden


@pytest.mark.parametrize("text", [
    "connect(user=user, password=password)", "def verify(passwd: bytes, salt: bytes):", '"password": SecretPrompt,', "password = get_password(user1)",
    "password = os.environ['DB_PASSWORD_2']", "password={0.password!r}", "token = os.environ['GITHUB_TOKEN']", "commit 97c04d8a1b2c3d4e5f60718293a4b5c6d7e8f901",
    "api_key: os.environ/OPENROUTER_API_KEY", "550e8400-e29b-41d4-a716-446655440000", "git clone git@github.com:me/repo.git",
])
def test_code_that_looks_like_a_key_is_kept(text):
    assert hide([text]) == [text]


@pytest.mark.parametrize("text, hidden", [
    ("lives at 12 High Street, Leeds LS1 4AP.", f"lives at {ADDRESS}, Leeds {ADDRESS}."), ("221B Baker St", ADDRESS), ("7 Old Mill Lane", ADDRESS),
    ("DOB: 01/02/1990", f"DOB: {BIRTH}"), ("born on 3 March 1985.", f"born on {BIRTH}."), ("date of birth is March 3rd, 1985", f"date of birth is {BIRTH}"),
    ("birthday 1990-02-01", f"birthday {BIRTH}"), ('{"dateOfBirth": "1990-02-01"}', f'{{"dateOfBirth": "{BIRTH}"}}'), ("birth_date='1990-02-01'", f"birth_date='{BIRTH}'"),
    ("NI: AB 12 34 56 C", f"NI: {ID}"), ("QQ123456C AB123456C", f"QQ123456C {ID}"), ("SSN 123-45-6789", f"SSN {ID}"), ("Passport no: 123456789", f"Passport no: {ID}"),
    ('"passport_number": "AB1234567"', f'"passport_number": "{ID}"'), ("NHS number 943 476 5919", f"NHS number {ID}"), ("tax-id 12-3456789", f"tax-id {ID}"),
    ("card 4111 1111 1111 1111.", f"card {BANK}."), ("4111111111111111", BANK), ("x;4111-1111-1111-1111;y", f"x;{BANK};y"), ("3782 822463 10005", BANK),
    ("GB82 WEST 1234 5698 7654 32", BANK), ("DE89370400440532013000", BANK),
    ("Email jane.smith+work@example.co.uk.", f"Email {EMAIL}."), ("<jane@example.com>", f"<{EMAIL}>"), ("mailto:jane@example.com", f"mailto:{EMAIL}"),
])
def test_personal_data_is_hidden(text, hidden):
    assert hide([text]) == [hidden]
    command = json.dumps({"text": f"one\n{text}\n\t{text}"})  # a command, where a new line is written as \n
    assert json.loads(hide([command])[0]) == {"text": f"one\n{hidden}\n\t{hidden}"}


@pytest.mark.parametrize("text", [
    "date: 2026-12-26", "created_at = '1990-02-01'", "dob = None", "birth_date: datetime.date", "passport_number: str", "import passport from 'passport'",
    "nhs_number = models.CharField(max_length=10)", "tax_id INTEGER NOT NULL", "0xAB123456", "SHA256 A1B2 C3D4", "10 Open Files", "3 Main Tasks", "E1 2AB3",
    "1234567890123456", "4111111111111112", "GB82 WEST 1234 5698 7654 33", "user_id=4111", "UTF8 1234", "2026-12-26T10:00:00", "npm passport@0.7.0",
    "@app.route('/users')", "git@github.com:me/repo.git", "npm install @types/node@22.1.0",
    "passport 0.7.0", "1-123-45-6789", "4111111111111111.5", "1766789012345",
])
def test_code_that_looks_like_personal_data_is_kept(text):
    assert hide([text]) == [text]


@pytest.mark.parametrize("text, hidden", [
    ("Please email Jane Smith and Tendai Moyo about the invoice.", f"Please email {NAME} and {NAME} about the invoice."),
    ("Regards, Siobhan O'Brien", f"Regards, {NAME}"), ("The customer is Priya Patel.", f"The customer is {NAME}."), ("Assigned to: Wei Zhang", f"Assigned to: {NAME}"),
    ("Patient John Doe was seen by Dr. Emily Carter on Monday", f"Patient {NAME} was seen by Dr. {NAME} on Monday"),
])
def test_full_names_are_hidden(text, hidden):
    assert hide([text]) == [hidden]


def test_a_name_is_hidden_in_the_whole_chat():
    """Also where it is hard to recognize."""
    assert hide(["id;Jane Smith;x7", "Please call Jane Smith."]) == [f"id;{NAME};x7", f"Please call {NAME}."]


@pytest.mark.parametrize("text", [
    "Claude Code reads the file", "raise Problem('Not Found')", "class JaneSmith(Model): pass", "cd /home/jane", "SELECT First Name FROM users",
    "GitHub Copilot and Visual Studio Code", "Access Tokens", "Returns None", "Redis Cache", "Proxy Admin", "Azure Blob Storage", "Load Config", "", "\n\n",
])
def test_code_that_looks_like_a_name_is_kept(text):
    assert hide([text]) == [text]


def test_any_text_stays_valid_json():
    """Sensitive data between quotes, backslashes, new lines and other alphabets."""
    mixed = random.Random(1)
    parts = [*KEYS.values(), "password=", "Tr0ub4dor3", "Jane Smith", "José Álvarez", "12 High Street", "DOB 1990-02-01", "4111111111111111", "é", "😀", "\ud83d",
             "C:\\new\\table", '"', "'", "\\", "\n", "\t", " ", ": ", "{", "}", "a"]
    for _ in range(200):
        text = "".join(mixed.choices(parts, k=8))
        for ascii_only in (True, False):
            once = json.dumps({"text": text}, ensure_ascii=ascii_only)
            json.loads(json.loads(hide([json.dumps({"inner": once})])[0])["inner"])
            json.loads(hide([once])[0])


def run(kind, **inputs):
    return asyncio.run(HideSensitiveData(guardrail_name="x").apply_guardrail(inputs, {}, kind))


def test_only_requests_are_changed():
    """Replies are left alone."""
    assert run("request", texts=["Please call Jane Smith."])["texts"] == [f"Please call {NAME}."]
    assert run("response", texts=["Please call Jane Smith."])["texts"] == ["Please call Jane Smith."]


def test_commands_in_the_chat_are_hidden_too():
    """LiteLLM gives these separately, sometimes without any text."""
    def call(text):
        return {"function": {"name": "sh", "arguments": json.dumps({"command": f"echo\n{text}"})}}
    key = KEYS["openrouter"]
    assert run("request", texts=["ok"], tool_calls=[call(key), call("ls")]) == {"texts": ["ok"], "tool_calls": [call(SECRET), call("ls")]}
    assert run("request", tool_calls=[call(key), {"function": {"name": "stop"}}])["tool_calls"] == [call(SECRET), {"function": {"name": "stop"}}]

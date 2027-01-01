# Prompts

**Every static instruction that a model gets is a file in this package.** Whoever wants to know or change what Nexus tells a model looks here, and not in the code that runs it.

The package has the texts and one small function, `load_prompt()`. **It decides nothing.** The component that asks the model names the files it needs, puts them in order and fills in the values.

```text
prompts/conversation/system.md ──┐
prompts/conversation/abilities.md ┴─► core/prompts.py ─► harness ─► model
     the texts                         the owner: which files,
                                       in which order, which values
```

## Which file is what

| File | What it is | Put together in |
|---|---|---|
| [conversation/system.md](conversation/system.md) | Who Nexus is in the written chat. `inference.system_prompt` can replace the whole instruction | [core/prompts.py](../core/prompts.py) |
| [conversation/voice-system.md](conversation/voice-system.md) | The same for spoken answers | [core/prompts.py](../core/prompts.py) |
| [conversation/abilities.md](conversation/abilities.md) | What the model cannot do. Follows both of them | [core/prompts.py](../core/prompts.py) |
| [conversation/tools.md](conversation/tools.md) | Replaces `abilities.md` in a run that has [tools](../harness/loop.py): a short list that says which tool to call when, and what to do with its result | [core/prompts.py](../core/prompts.py) |
| [conversation/voice-tools-system.md](conversation/voice-tools-system.md), [conversation/voice-tools-style.md](conversation/voice-tools-style.md) | Before and after `tools.md` in a spoken run, instead of `voice-system.md`. In front, the instruction to be brief kept the model from searching | [core/prompts.py](../core/prompts.py) |
| [conversation/web-search.md](conversation/web-search.md), [conversation/other-tool.md](conversation/other-tool.md) | The lines of the list in `tools.md`, one for each tool of the run: for a web search, and for any other tool | [core/prompts.py](../core/prompts.py) |
| [conversation/today.md](conversation/today.md) | The date. Only together with `web-search.md`, at the end | [core/runtime.py](../core/runtime.py) |
| [conversation/after-tools/result.md](conversation/after-tools/result.md) | Around each result of a tool, so that the words of others can be told apart | [core/prompts.py](../core/prompts.py), [harness/loop.py](../harness/loop.py) |
| [conversation/after-tools/answer-now.md](conversation/after-tools/answer-now.md) | At the end of the last result: answer now, without further tools | The same |
| [conversation/after-tools/question.md](conversation/after-tools/question.md), [conversation/after-tools/long-question.md](conversation/after-tools/long-question.md) | What it says about the message of the user: repeated, or only mentioned if it is long | The same |
| [conversation/after-tools/today.md](conversation/after-tools/today.md), [conversation/after-tools/dates-ahead.md](conversation/after-tools/dates-ahead.md), [conversation/after-tools/no-date-ahead.md](conversation/after-tools/no-date-ahead.md) | What it says about the dates in web pages | The same, and [harness/tools/dates.py](../harness/tools/dates.py) |
| [conversation/after-tools/written.md](conversation/after-tools/written.md), [conversation/after-tools/spoken.md](conversation/after-tools/spoken.md) | How to answer: in the chat, or aloud | The same |
| [conversation/voice-language.md](conversation/voice-language.md) | Added if speech recognition knows the language | [core/prompts.py](../core/prompts.py), [harness/generation.py](../harness/generation.py) |
| [routing/system.md](routing/system.md) | How to choose a skill | [core/prompts.py](../core/prompts.py), [harness/routing_prompt.py](../harness/routing_prompt.py) |
| [routing/request-language.md](routing/request-language.md) | The question about the language of the request | The same |
| [routing/labels/](routing/labels/) | What each label without a skill means. The file has the name of the label. `general_question_with_tools` replaces `general_question` while tools are permitted | The same |
| [skills/datetime/description.md](skills/datetime/description.md) | **For routing:** when to choose date and time. The skill itself asks no model | [skills/datetime/skill.py](../skills/datetime/skill.py) |
| [skills/datetime/query.md](skills/datetime/query.md) | Its argument | The same |
| [skills/datetime/query-time.md](skills/datetime/query-time.md), [skills/datetime/query-date.md](skills/datetime/query-date.md), [skills/datetime/query-weekday.md](skills/datetime/query-weekday.md) | The values of the argument | The same |
| [skills/datetime/shift-description.md](skills/datetime/shift-description.md) | **For routing:** when to choose the date some days, weeks, months or years from today | [skills/datetime/calculation.py](../skills/datetime/calculation.py) |
| [skills/datetime/shift-unit.md](skills/datetime/shift-unit.md), [skills/datetime/shift-amount.md](skills/datetime/shift-amount.md), [skills/datetime/shift-wanted.md](skills/datetime/shift-wanted.md), [skills/datetime/shift-wanted-date.md](skills/datetime/shift-wanted-date.md), [skills/datetime/shift-wanted-month.md](skills/datetime/shift-wanted-month.md), [skills/datetime/shift-wanted-year.md](skills/datetime/shift-wanted-year.md) | Its arguments | The same |
| [skills/datetime/difference-description.md](skills/datetime/difference-description.md) | **For routing:** when to choose how long it is until or since a time | The same |
| [skills/datetime/difference-direction.md](skills/datetime/difference-direction.md), [skills/datetime/difference-until.md](skills/datetime/difference-until.md), [skills/datetime/difference-since.md](skills/datetime/difference-since.md), [skills/datetime/difference-hour.md](skills/datetime/difference-hour.md), [skills/datetime/difference-minute.md](skills/datetime/difference-minute.md) | Its arguments and their values | The same |
| [skills/translation/description.md](skills/translation/description.md) | **For routing:** when to choose translation | [skills/translation/skill.py](../skills/translation/skill.py) |
| [skills/translation/text.md](skills/translation/text.md), [skills/translation/target-language.md](skills/translation/target-language.md) | Its arguments | The same |
| [skills/translation/system.md](skills/translation/system.md) | How to translate | [skills/translation/prompt.py](../skills/translation/prompt.py) |
| [skills/translation/user.md](skills/translation/user.md) | The frame around the text of the user | [skills/translation/prompt.py](../skills/translation/prompt.py) |

## How to use it

### Change a wording

1. Edit the file. The code stays as it is.
2. Restart Nexus. Files are read once, at the start.
3. Run `uv run pytest tests/unit/test_prompts.py`. **It fails, and that is intended:** the fingerprint is another one. Enter the new one in the test, so that the change is a decision.
4. Think about what was measured with the earlier wording. The experiments are named in the module that puts the prompt together.

### Give a new skill its prompt

Only a skill that asks a model needs one. For a skill `summary`:

1. Create `prompts/skills/summary/system.md`, with the name of the package in `hic_svnt_nexus/skills/`:

   ```text
   Summarize the user's text in {language}. Reply with the summary only.
   ```

2. Load it in `skills/summary/prompt.py`, and fill in the values for each request:

   ```python
   from hic_svnt_nexus.harness.inference import GenerationOptions
   from hic_svnt_nexus.harness.prompts import PromptIdentity, SkillPrompt
   from hic_svnt_nexus.prompts import load_prompt

   _SYSTEM = load_prompt("skills/summary/system")
   _IDENTITY = PromptIdentity.of("summary", _SYSTEM)  # The text before any value is filled in.


   def build_prompt(text: str, language: str) -> SkillPrompt:
       system = _SYSTEM.format(language=language)
       return SkillPrompt(_IDENTITY, system, text, GenerationOptions(300, temperature=0))
   ```

3. Ask with `await context.model.generate(build_prompt(...))`. Record, diagnostics and *Inspect* on the Activity page work without anything else.
4. Add its fingerprint to `tests/unit/test_prompts.py`, and a line to the table above.

[skills/translation/prompt.py](../skills/translation/prompt.py) is a complete example. It also separates the text of the user from the instructions.

### Divide a prompt

Add a file with a name that says what it is, such as `abilities.md`, and load it where the prompt is put together. Do this if two prompts share a text, or if a part is only sometimes needed, and not for its own sake.

### See what a model really gets

*Inspect* in the Request details on the Activity page shows the complete request, if *Store model calls* is on in Settings.

## What is not here

- **Which arguments and values a skill has,** and their names, are in its `skill.py`; only their descriptions are here. The [prompt](../harness/routing_prompt.py), the schema and the check of the answer are generated from both, together with the words that connect the lists, such as `Labels:` and `One of:`.
- **Reports of the loop about a call,** such as *Not executed: the arguments are wrong*, and the marks of dates, such as *[past]*, are in [harness/loop.py](../harness/loop.py) and [harness/tools/dates.py](../harness/tools/dates.py). They say what has happened, and instruct nobody. **No fingerprint covers them.**
- **Values** such as the names of languages, and everything that a user said.

## Rules

- `skills/` has the names of the packages in `hic_svnt_nexus/skills/`.
- **A file is sent as it is,** without its last line break. A line break inside is sent too, so a paragraph is one line. No headings or comments: the model would read them.
- `{name}` is filled in by the component. Other braces have to be doubled in such a file.
- **Nothing is loaded by itself.** A component names each file in the code, `load_prompt("routing/system")`. A test finds files that nobody uses.
- **Another wording is another prompt.** Its fingerprint changes in the records, tests with that fingerprint fail, and what was measured with the earlier one no longer applies.

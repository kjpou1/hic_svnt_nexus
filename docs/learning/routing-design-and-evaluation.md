# Routing — Design Rationale and Evaluation

## 1. Purpose

This document records the investigation, experiments and architectural decisions that led to the routing architecture of Hic Svnt Nexus.

It complements the living technical reference:

[Routing Architecture](../components/routing.md)

The architecture document explains how routing works.

This document explains why it works that way.

## 2. Original Problem

Nexus initially used deterministic phrase matching to identify requests that could be handled by a skill.

This was appropriate for requests such as:

- What time is it?
- What is today's date?
- What day of the week is it?

However, deterministic phrase matching has limitations:

- Users express the same intention in many different ways.
- Speech recognition introduces variations.
- Nexus supports multiple languages.
- Some skills require arguments extracted from natural language.
- Maintaining phrases becomes more difficult as capabilities grow.

The objective was not to replace deterministic routing.

The objective was to preserve its advantages while supporting requests that cannot easily be expressed through predefined phrases.

## 3. Research Questions

The investigation focused on the following questions:

1. Can semantic similarity replace deterministic phrase matching?
2. Can a small model reliably select a skill?
3. Can specialised decision models outperform general-purpose language models?
4. Can a router identify unsupported actions?
5. Can it distinguish uncertainty from an unsupported request?
6. Can it extract both intent and arguments?
7. Is one inference call necessarily faster than two?
8. Can these approaches coexist without changing the agent engine?
9. Can routing remain local, observable and inexpensive?

## 4. Approaches Considered

```mermaid
flowchart TD
    Problem["Natural-language routing"]

    Problem --> Regex["Deterministic phrases"]
    Problem --> Semantic["Semantic similarity"]
    Problem --> Extractor["Intent and entity extraction"]
    Problem --> Decision["Specialised decision models"]
    Problem --> LLM["Constrained LLM classification"]

    Regex --> Composite["Composable routing architecture"]
    Semantic -.-> Composite
    Extractor -.-> Composite
    Decision -.-> Composite
    LLM --> Composite
```

Solid connections represent the strategies implemented at the Milestone 06 baseline.

Dotted connections represent investigated alternatives that could be introduced through the same architecture.

| Approach            | Principle                                       | Main consideration                                    |
| ------------------- | ----------------------------------------------- | ----------------------------------------------------- |
| Phrase matching     | Explicit deterministic rules                    | Fast and predictable, but limited linguistic coverage |
| Semantic routing    | Similarity to example utterances                | Fast, but difficult rejection and argument extraction |
| Entity extraction   | Identify intent and relevant text               | Quality depends on task and model                     |
| Decision models     | Specialised constrained decisions               | Promising latency and classification performance      |
| General-purpose LLM | Select intent and generate structured arguments | Flexible, but requires inference and validation       |

## 5. Separate Research Laboratory

Routing models were investigated in the separate `decision-routing-lab` project.

The intention was to evaluate possible implementations without introducing experimental dependencies or assumptions into the Nexus harness.

Nexus would define the routing contract.

The laboratory would investigate implementations of that contract.

```mermaid
flowchart LR
    Lab["decision-routing-lab"]
    Data["Evaluation requests"]
    Models["Candidate routing models"]
    Measurements["Accuracy, latency, memory, failures"]

    Decision["Architecture and model selection"]
    Nexus["Hic Svnt Nexus"]
    Contract["Router protocol"]

    Data --> Lab
    Models --> Lab
    Lab --> Measurements
    Measurements --> Decision
    Decision --> Nexus
    Contract --> Nexus
```

The laboratory and Nexus are related, but their results are not interchangeable.

A model evaluated using one set of capabilities, prompts and arguments must be evaluated again when those conditions change.

## 6. Experiment 001 — Local Intent Routing

### Objective

Compare local approaches for selecting a capability and rejecting unsupported requests.

One question came from [Experiment 019](#8-experiment-019--native-tool-calling), where Qwen3.5-9B made only 33 of 60 required tool calls with the best of three prompts. Can the same model recognize the right action when it must choose from a closed list and answer in constrained JSON?

The development experiments used:

- English, Italian and Spanish requests.
- Six candidate tools.
- An Apple M2 Max.
- A common pilot set of 120 requests.
- A calibration set of 276 requests, which was not used to write the regex rules.

The Italian and Spanish requests had not yet been reviewed by native speakers.

### Development results

| Router                   | Pilot mean score | Calibration mean score | Median latency |  p99 latency |
| ------------------------ | ---------------: | ---------------------: | -------------: | -----------: |
| Perplexity Decider Flash |            98.1% |                  99.1% |         376 ms |       548 ms |
| Clef-Flash               |            97.2% |                  98.2% |       1,025 ms |     1,225 ms |
| Qwen3.5-9B               |            94.4% |                  95.9% |         401 ms |       791 ms |
| Regex                    |            94.4% |                  80.2% |   Not measured | Not measured |
| Liquid d1-2B             |            89.8% |                  96.5% |         102 ms |       112 ms |
| Qwen3.5-4B               |            82.4% |                  96.5% |         260 ms |       677 ms |
| GLiNER2.5-multi-Decide   |            79.6% |                  78.4% |          82 ms | Not recorded |
| Semantic Router / MiniLM |            74.1% |           Not measured |           3 ms | Not recorded |

The latency is for choosing the intent only. GLiNER ran on the CPU.

These figures are development results, not a final ranking.

The held-out evaluation set had not yet been created.

The regex rules were developed using the pilot data, and the GLiNER threshold was selected using calibration data. These conditions must be considered when interpreting the results.

The mean score combines correct routing of tool requests and rejection of unsupported actions. It is not simply overall request accuracy.

![Bar chart of the median intent-routing latency of seven routers. Semantic Router is fastest with 3 ms, the selected Qwen3.5-9B needs 401 ms, and Clef-Flash is slowest with 1,025 ms.](images/router-median-latency.png)

### Memory

| Router                   | Once loaded, or after the first request | Highest reading |
| ------------------------ | --------------------------------------: | --------------: |
| Semantic Router / MiniLM |                                  0.9 GB |          0.9 GB |
| GLiNER2.5-multi-Decide   |                                  2.3 GB |          3.5 GB |
| Liquid d1-2B             |                                  3.0 GB |          5.2 GB |
| Perplexity Decider Flash |                                  6.4 GB |          7.1 GB |
| Clef-Flash               |                                  7.6 GB |         13.1 GB |
| Qwen3.5-9B               |                           7.7 to 8.0 GB |         20.4 GB |
| Qwen3.5-4B               |                                  4.1 GB |         21.2 GB |

![Bar chart of the highest memory reading of seven routers, from 0.9 GB for Semantic Router to 20.4 GB for the selected Qwen3.5-9B and 21.2 GB for Qwen3.5-4B.](images/router-peak-memory.png)

The peaks of the two Qwen models do not show the size of the models. That is why the smaller one has the higher peak.

Under Ollama, their memory rose during hundreds of requests, fell and rose again. The probable cause is that the server keeps earlier prompts for reuse, up to a limit. This was not confirmed. A limit for that cache could matter more than the choice of model.

The methods of measurement differ. Perplexity's first value is resident memory and its highest is the peak reported by MLX. The peak of Qwen3.5-9B comes from the later Experiment 002.

For planning, budget approximately 20 GB for sustained use of Qwen3.5-9B under the tested Ollama configuration. Three figures must be distinguished:

| Qwen3.5-9B                                   |          Size |
| -------------------------------------------- | ------------: |
| Download                                     |        7.6 GB |
| Memory after the first request               | 7.7 to 8.0 GB |
| Highest measured memory during sustained use |       20.4 GB |

The recommendation follows from the last figure. It was measured on one Apple M2 Max, and other configurations may differ. The report does not name the version of Ollama for this reading.

### Unsupported action rejection

| Model                    | Incorrect tool selections on 159 unsupported requests |
| ------------------------ | ----------------------------------------------------: |
| Qwen3.5-9B               |                                                     1 |
| Perplexity Decider Flash |                                                     3 |
| Clef-Flash               |                                                     8 |
| Qwen3.5-4B               |                                                    10 |
| Liquid d1-2B             |                                                    13 |

Thresholds improved rejection for some decision models, but the thresholds were selected using development data.

### Strengths and weaknesses of the simpler approaches

| Approach                 | What worked                                                   | Why it was not sufficient alone                          |
| ------------------------ | ------------------------------------------------------------- | -------------------------------------------------------- |
| Regex                    | On calibration data, no tool for any request that needed none | Missed 57 of 144 tool requests on calibration data       |
| Semantic Router / MiniLM | By far the fastest measured                                   | Selected the right tool for only 34 of 54 pilot requests |
| GLiNER2.5-multi-Decide   | Fast                                                          | Rejected only 2 of 18 near misses                        |

A near miss mentions the subject of a tool but asks for something that the tool cannot do. GLiNER matched the subject rather than the action.

The regex rules of the laboratory are not the phrases of Nexus. The phrases were checked separately, with other questions: they recognized 6 of 12 authored questions that need the clock, and matched none of 32 that they should not. See [Teachable Moment 14](Nexus-Teachable-Moment-14-From-Utterance-to-Skill.md#5-what-we-measured). The two results must not be combined or compared.

### Constrained selection with Qwen3.5-9B

Qwen3.5-9B selected the right tool for 48 of 54 pilot requests and 134 of 144 calibration requests.

This shows that the model can make the distinction. It does not explain why native tool calling failed, and it is [not a direct comparison](#evidence-and-limitations).

### Complete list or shortlist

Experiment 002 investigated whether a preselected list of tools helps Qwen3.5-9B.

| 50 tools                    | Right tool | Median latency |
| --------------------------- | ---------: | -------------: |
| Complete list               |    189/198 |         453 ms |
| The five most similar tools |    158/198 |         636 ms |

The shortlist was less accurate. It was also slower once the prompt was cached, because a changing list cannot be reused. A smaller test with 100 tools agreed.

This is not a universal rule. The experiment used short descriptions, one model, one server and a simple retriever. For a single request without a cached prompt, the shortlist was faster.

### Findings

- Specialised decision models can produce competitive classification results.
- Smaller models can offer substantial latency improvements.
- Correctly selecting a capability is different from correctly rejecting an unsupported action.
- A confidence score is not automatically a reliable basis for escalation.
- Differences of a few percentage points were not sufficient to establish a definitive winner.
- At the tested scale, a complete and unchanging list of tools was better than a shortlist.

### What this meant for Nexus

Sections [9](#9-why-qwen35-9b-was-selected) and [10](#10-why-composable-routing-was-chosen) explain the decisions. This section adds what the experiments contributed.

- PhraseRouter remains the first routing stage. A request that it recognizes needs no model.
- LLMRouter is off by default until its decisions have been evaluated. When it is enabled, it receives the requests that no phrase matches.
- LLMRouter is not tied to a model. It uses the model that is configured for conversation, which was already Qwen3.5-9B. No separate routing model or inference runtime was needed.
- It offers all skills that declare arguments, in a prompt that is built once. There is no shortlist.
- The answer of the model is a proposal. LLMRouter checks its form, the skill and the arguments against the skill declarations before it creates a SkillCall. An argument that is free text must also appear in the request.
- This cannot detect every error. A wrong value from a list of choices looks valid. See [ADR 0012](../adr/0012-model-assisted-routing.md).

The shared model has a possible cost: routing and conversation can displace each other's cached prompt. The laboratory did not test this. In a [live test of Nexus](../specifications/milestone-06-llm-router-design.md#13-live-verification), one conversation reused no cached tokens after a routing call, although it had earlier turns. The cause was not proven.

### Still unknown

- The results in conversations with several turns. LLMRouter does not see earlier turns.
- How much routing and conversation slow each other down.
- Whether low confidence can reliably decide when to ask a stronger model. Qwen3.5-9B provides no confidence score.

Source: `decision-routing-lab/results/leaderboard.md` and the reports of Experiments 001 and 002.

## 7. Experiment 005 — Intent and Arguments

### Objective

Investigate whether a model can select a capability and extract its arguments in one inference call.

This matters because a skill name is not necessarily sufficient to execute the skill.

For example, selecting DateTimeSkill also requires deciding whether the user requested the time, date or weekday.

The experiment used 41 authored requests in three languages, producing 123 evaluation rows.

### Results

| Model                    | Intent and every argument correct | One-call median | Two-call median |
| ------------------------ | --------------------------------: | --------------: | --------------: |
| Qwen3.5-9B               |                               89% |          758 ms |        1,054 ms |
| Perplexity Decider Flash |                               84% |        2,009 ms |          830 ms |
| Qwen3.5-4B               |                               81% |          886 ms |          891 ms |
| Liquid d1-2B             |                               74% |          408 ms |          169 ms |

Qwen3.5-9B achieved the highest combined intent-and-argument accuracy of the tested one-call configurations, with 109 of 123 requests. With two calls, the same model reached 112 of 123, a difference too small to be reliable.

It was not superior in every category. Perplexity Decider Flash was better with numbers, 6 of 6 against 4 of 6, and with requests that lacked a detail, 10 of 15 against 8 of 15.

Clef-Flash could not produce free-text arguments and was unsuitable for general argument extraction.

### Text extraction for translation

| Model                    | Source text copied exactly |
| ------------------------ | -------------------------: |
| Qwen3.5-9B               |                      21/21 |
| Qwen3.5-4B               |                      21/21 |
| Perplexity Decider Flash |                       9/21 |
| Liquid d1-2B             |                       6/21 |

### Findings

One inference call can return intent and arguments together.

However, reducing the number of inference calls does not necessarily reduce latency.

General-purpose language models can select an intent and generate only its relevant arguments.

Some specialised decision models must evaluate questions for multiple capabilities simultaneously when using a single-call approach.

This increases their workload.

```mermaid
flowchart TD
    Request["User request"]

    Request --> One["One-call approach"]
    Request --> Two["Two-call approach"]

    One --> Combined["Intent and arguments"]
    Combined --> ValidateOne["Validate result"]

    Two --> Intent["Identify intent"]
    Intent --> Args["Extract relevant arguments"]
    Args --> ValidateTwo["Validate result"]

    ValidateOne --> Decision["RouteDecision"]
    ValidateTwo --> Decision
```

The harness should not impose a particular number of inference calls inside a router implementation.

It should receive one final routing decision.

### Failures observed

All evaluated models showed some incorrect handling of missing information.

A request without a complete device description could be assigned an invented device.

Some models altered, shortened or omitted source text.

Some generated malformed or incomplete JSON.

These findings reinforced the need for deterministic validation after inference.

Source: `decision-routing-lab/results/005-intent-and-arguments/README.md`.

## 8. Experiment 019 — Native Tool Calling

### Objective

Investigate whether the local general-purpose language model could reliably decide when to invoke tools, provide the correct arguments and use tool results to answer a request.

This experiment investigated an alternative to explicit routing: allowing the conversational model itself to decide whether to use a capability.

### Experimental setup

- Model: Qwen3.5-9B.
- Provider: local Ollama.
- Context size: 4096 tokens.
- Languages: English, Italian and Spanish.
- 63 authored questions.
- 1,161 experimental runs.
- 1,411 model calls.
- Simulated clock, allowing answers to be checked.
- Maximum of five model calls per run.

Two tools were provided:

```text
get_current_datetime()

add_days(date, days)
```

Three system prompt variants were evaluated:

| Variant   | Instructions                                                                                         |
| --------- | ---------------------------------------------------------------------------------------------------- |
| Denies    | Explicitly states that the model has no tools or access to live information                          |
| Silent    | Contains no instructions concerning tool access                                                      |
| Describes | Explicitly instructs the model to use available tools when required and never guess live information |

Tool definitions were supplied in all three variants.

The first variant intentionally contradicted the supplied tool definitions.

### Predefined acceptance criteria

| Criterion               |                    Required |         Observed |
| ----------------------- | --------------------------: | ---------------: |
| Required tool calls     |                At least 90% |              55% |
| Unnecessary tool calls  |                  At most 5% |               0% |
| Normal execution length | Fewer than five model calls | Maximum of three |

The necessary-tool-call criterion was missed substantially.

### Required tool selection

| Prompt variant | Required tool calls made | Invented date or time |
| -------------- | -----------------------: | --------------------: |
| Denies         |                     0/60 |                     0 |
| Silent         |                    18/60 |                    32 |
| Describes      |                    33/60 |                    23 |

With temperature set to zero, the explicit tool-use prompt produced only seven required calls out of twelve.

Explicit instructions improved tool selection but did not make it reliable.

The model frequently produced a confident answer without obtaining the information required to answer correctly.

### Multi-step execution

Questions such as:

```text
What date is it in 45 days?
```

required two dependent operations:

1. Retrieve the current date.
2. Calculate a date relative to the retrieved value.

The intended execution was:

```mermaid
sequenceDiagram
    participant M as Model
    participant C as Clock tool
    participant D as Date calculation tool

    M->>C: get_current_datetime()
    C-->>M: Current date

    M->>D: add_days(current_date, 45)
    D-->>M: Calculated date

    Note over M: Answer using the verified result
```

However, the model occasionally attempted both calls simultaneously.

```mermaid
sequenceDiagram
    participant M as Model
    participant C as Clock tool
    participant D as Date calculation tool

    Note over M: Current date is still unknown

    par Clock request
        M->>C: get_current_datetime()
    and Calculation request
        M->>D: add_days(invented_date, 45)
    end

    C-->>M: Actual current date
    D-->>M: Result based on invented date

    Note over M: Calculation may be incorrect
```

Observed results:

| Execution strategy                  | Correct results |
| ----------------------------------- | --------------: |
| Clock followed by date calculation  |             3/3 |
| Clock followed by mental arithmetic |           16/47 |
| Both tools simultaneously           |            2/10 |
| Date calculation alone              |             0/2 |
| No tool call                        |            0/46 |

The model was unable to reliably establish dependencies between tool calls.

### Argument quality

When the required arguments were present in the user's request, the model produced correct arguments in 58 of 58 calls.

When the arguments depended on the result of the clock tool, only 3 of 15 were correct.

This distinguishes two different capabilities:

- Extracting an argument from supplied information.
- Obtaining and correctly using information produced by another tool.

Success at the first does not imply success at the second.

### What the model did well

The experiment did not demonstrate that the model was incapable of using tools.

When the correct single clock call had been made, the model generally interpreted the result correctly.

Under the explicit tool-use prompt, 50 of 50 answers following such a single call were correct.

The primary failure was deciding when to make the required call and correctly sequencing dependent operations.

### Thinking mode

A small additional investigation enabled thinking mode.

For two tested questions, the silent and explicit tool-use prompts produced 12 of 12 correct results with the appropriate tool calls.

However, latency increased substantially:

- Approximately 2.9–4.8 seconds for the simpler operation.
- Approximately 7.1–8.9 seconds for the two-step operation.

One contradictory-prompt run consumed its thinking-token allowance in approximately 46 seconds without producing an answer.

The sample was too small to establish that thinking mode reliably solves tool-use decisions.

### Tool-call overhead

Two small tool definitions added approximately 354 input tokens.

No significant additional latency was observed when these definitions were cached.

Uncached overhead was not measured.

### Architectural consequences

The experiment demonstrated that supplying tool definitions does not guarantee their correct use.

A valid tool-call format is not sufficient evidence that the underlying decision is correct.

The model may:

- Fail to call a required tool.
- Invent an answer when a tool is needed.
- Supply arguments based on information it has not obtained.
- Execute dependent operations in the wrong order.
- Interpret a missing tool result incorrectly.

This reinforced the need for an explicit distinction between routing, validation and execution.

For Milestone 06, Nexus adopted constrained model-assisted routing rather than depending on the conversational model to autonomously decide when tools are required.

```mermaid
flowchart TD
    Request["User request"]

    Request --> Native["Autonomous native tool calling"]
    Request --> Routed["Explicit routing"]

    Native --> ModelDecision["Model decides whether to call a tool"]
    ModelDecision --> Risk["Possible omission, guessing or incorrect sequencing"]

    Routed --> Router["Dedicated routing decision"]
    Router --> Validate["Deterministic validation"]
    Validate --> Engine["Controlled execution by AgentEngine"]
```

These are distinct architectural approaches.

The experiments did not establish that native tool calling is unsuitable for all models or tasks.

They established that autonomous tool calling with the tested local model and configuration did not meet our reliability criterion.

Native tool execution and iterative model interaction were therefore reserved for Milestone 07.

The new milestone must address reliable execution, validation, dependencies, failure handling and evaluation rather than assume that exposing tools to a model is sufficient.

### Evidence and limitations

This experiment involved one model, two tools, a limited set of prompt variants and repeated runs of a relatively small set of questions.

The results should not be generalized to all language models.

Native tool calling and constrained routing were evaluated using different datasets and conditions. Their percentages are not directly comparable as a controlled head-to-head benchmark.

Full experiment report:

[EXP-019 — Tool calling with the local model](experiments/EXP-019-Tool-Calling.md)

Related learning material:

[Nexus Teachable Moment 10 — What a Prompt Says About Abilities](Nexus-Teachable-Moment-10-What-a-Prompt-Says-About-Abilities.md)

## 9. Why Qwen3.5-9B Was Selected

Qwen3.5-9B was selected as the initial implementation for Nexus.

This was an engineering decision informed by the development experiments, not a declaration that Qwen was the best possible routing model.

The deciding considerations were:

- Competitive intent-selection results.
- Strong rejection of unsupported requests.
- Better free-text argument extraction than the specialised decision models investigated.
- Support for returning intent and arguments together.
- Existing integration with Ollama.
- Local inference.
- A simpler initial implementation.

The specialised decision models remain interesting alternatives.

Perplexity Decider Flash achieved better intent-selection scores in the development experiments.

Liquid d1-2B demonstrated substantially lower decision latency.

Neither advantage eliminated the need to consider argument quality, unsupported action rejection and integration complexity.

The decision was therefore to proceed with a working general-purpose router and retain the other approaches as future candidates.

## 10. Why Composable Routing Was Chosen

The investigation showed that different routing approaches solve different problems.

There was no strong reason to make the entire harness dependent on one routing strategy.

Deterministic phrases remain valuable for common requests that can be handled without inference.

Model-assisted routing adds natural-language flexibility.

Specialised decision models could later provide a faster intermediate layer.

This led to a composable architecture:

```mermaid
flowchart TD
    Request["Request"]
    Phrases["PhraseRouter"]
    LLM["LLMRouter"]
    Decision["RouteDecision"]
    Engine["AgentEngine"]

    Request --> Phrases
    Phrases -->|"Selected"| Decision
    Phrases -->|"No match"| LLM
    LLM --> Decision
    Decision --> Engine
```

The engine receives one decision, regardless of which routing strategy produced it.

### Alternatives rejected

| Alternative                                   | Reason                                                                                   |
| --------------------------------------------- | ---------------------------------------------------------------------------------------- |
| Deterministic phrases only                    | Insufficient natural-language coverage                                                   |
| Every request goes directly to an LLM         | Unnecessary inference for deterministic requests                                         |
| One specialised decision model for everything | Development results did not establish sufficient general argument-extraction reliability |
| Routing logic inside AgentEngine              | Couples orchestration to implementation                                                  |
| Separate registry of model capabilities       | Duplicates skill declarations                                                            |
| Fixed intent catalogue with prewritten calls  | Does not generalize to skills requiring dynamic arguments                                |
| Autonomous native tool calling                | Required tool selection and dependent execution did not meet our reliability requirements in EXP-019 |

The architecture was accepted independently of the final model-selection decision.

See [ADR 0010](../adr/0010-composable-routing.md).

## 11. Building Model-Assisted Routing in Nexus

The initial implementation introduced:

- A typed Router protocol.
- RouteDecision.
- CompositeRouter.
- RouteStep continuation policies.
- Ordered routing attempt records.
- LLMRouter.
- Dynamic routing prompt and schema construction.
- Independent response validation.

Skill declarations became the authoritative source for available capabilities.

The router does not maintain a second registry.

```mermaid
flowchart LR
    Skill["Skill declarations"]

    Skill --> Prompt["System prompt"]
    Skill --> Schema["Response schema"]
    Skill --> Validation["Response validation"]

    Prompt --> Model["LLM"]
    Schema --> Model
    Model --> Validation
    Validation --> Decision["RouteDecision"]
```

This allows new capabilities to be introduced without changing the core routing algorithm.

## 12. Experiment 021 — Introducing TranslationSkill

TranslationSkill provided the first significant test of the extensibility of the model-assisted routing architecture.

### Questions investigated

- Would existing generic routing labels compete with a new skill?
- Could a new skill declare its capabilities without changing LLMRouter?
- Could translation source text and target language be extracted together?
- How should unsupported target languages be handled?

### Generic routing labels

The original general-question label included translation as an example.

The unsupported-action label also contained examples of actions that Nexus could not perform.

These examples could conflict with future registered capabilities.

Three generic wording variants were investigated.

No difference in intent selection was observed across the initial 45 authored requests.

The examples were removed to avoid making the generic routing policy dependent on the current catalogue of skills.

### Unsupported target languages

An initial implementation offered English, Italian and Spanish as enumerated choices.

When the user requested an unsupported language, the model sometimes selected one of the supported languages instead.

The declaration was therefore changed to request the language name exactly as written by the user.

This enabled the router to validate whether the extracted text actually appeared in the request.

TranslationSkill became responsible for resolving that name to a supported language.

### Result

With the revised declaration, both tested generic wording variants produced the expected decisions on the 54-request development set.

These results were not independent validation, because the design was influenced by part of that data.

The important architectural result was that TranslationSkill could be introduced without modifying the LLMRouter or CompositeRouter algorithms.

See:

[EXP-021 — Generic Labels and a New Skill](experiments/EXP-021-Generic-Labels-and-a-New-Skill.md)

## 13. Observability as a Research Requirement

During live testing, routing duration and token counts were visible, but these were insufficient to explain why the model made a particular decision.

The operator needed to inspect:

- Exactly which skills were offered.
- Their descriptions and arguments.
- The system prompt.
- The response schema.
- The user message.
- The inference parameters.
- The raw model response.
- The validated routing decision.

This led to detailed inference diagnostics through the common ModelCall infrastructure.

```mermaid
flowchart LR
    Request["Actual model request"]
    Model["Language model"]
    Response["Raw model response"]
    Validate["Deterministic validation"]
    Decision["Routing decision"]

    Request --> Model
    Model --> Response
    Response --> Validate
    Validate --> Decision

    Request -.-> Diagnostics["Local inference diagnostics"]
    Response -.-> Diagnostics
    Decision -.-> Diagnostics
```

Observability is not merely operational logging.

It provides the evidence needed to investigate routing mistakes, prompt changes and model behaviour.

Diagnostic capture is optional and subject to retention, redaction and storage policies.

See [ADR 0013](../adr/0013-inference-observability-and-diagnostics.md).

## 14. Prompt Architecture Evolution

The original prompt instructions were defined within Python modules.

As the number of prompts increased, this made them more difficult to discover and maintain.

The architecture evolved through three stages:

```mermaid
flowchart TD
    Initial["Prompts embedded in application code"]
    Owners["Separate prompt modules with explicit owners"]
    Resources["Centralised static prompt resources"]
    Construction["Decentralised prompt construction"]

    Initial --> Owners
    Owners --> Resources
    Resources --> Construction
```

The final decision was:

- Centralised static prompt resources.
- Explicit resource loading.
- Decentralised prompt construction.
- One shared model invocation infrastructure.
- Prompt identity and fingerprint tracking.

No general-purpose prompt registry was needed at this stage.

The extraction preserved the rendered prompts and fingerprints.

This allowed the organisational change to be separated from any change in model behaviour.

See [ADR 0011](../adr/0011-prompts-and-model-access-for-skills.md).

## 15. Live Verification

The routing architecture was tested live with the physical Donkey voice terminal and the local Qwen3.5-9B model.

The live verification demonstrated several execution paths.

| Request type                    | Routing path             | Execution                           |
| ------------------------------- | ------------------------ | ----------------------------------- |
| Recognized time phrase          | PhraseRouter             | DateTimeSkill                       |
| Unrecognized time phrasing      | PhraseRouter → LLMRouter | DateTimeSkill                       |
| Unsupported remote time request | PhraseRouter → LLMRouter | Unsupported response                |
| General knowledge question      | PhraseRouter → LLMRouter | Conversation model                  |
| Translation request             | PhraseRouter → LLMRouter | TranslationSkill and its model call |

These tests established that the architecture works through the actual voice pipeline.

They did not establish statistically reliable routing accuracy.

The live tests also demonstrated why deterministic routing remains valuable: a recognized phrase avoids model routing latency entirely.

### Automated browser testing is separate

Automated tests exercise the chat and Activity pages in real browsers. Tests that need a routing decision from a model use a simulated Ollama server with prepared answers.

They verify the software: how requests, routing decisions and errors are processed and displayed. They say nothing about the quality of the model's decisions.

Routing with the real model has not been confirmed live from the browser chat.

## 16. What We Learned

### Routing is not execution

A router should return a decision, not perform an action.

### No match is not unsupported

A router without an opinion should not prevent another routing strategy from being consulted.

### Classification is not sufficient

Argument quality and unsupported action rejection are equally important.

### Fewer model calls do not guarantee lower latency

The amount of computation performed inside each call matters.

### Model output requires validation

A well-formed response can still contain incorrect or invented information.

### Model selection should remain replaceable

The harness should not depend on a particular routing model.

### Observability is essential

We must be able to inspect what was actually submitted and returned before attempting to explain or improve behaviour.

### Development results are not final evaluation

Data used to select prompts, thresholds or model implementations cannot serve as independent evidence of their final performance.

## 17. Remaining Evaluation Work

A first [evaluation of routing and translation](../../evals/README.md) with the complete production prompt ran on 2026-12-31. It covers translation requests only, among them negated and undecided targets, and is kept as a [historical snapshot](../../evals/benchmarks/translation/README.md) and not as a baseline. It is no held-out dataset, and settles none of the following points completely.

The following work remains necessary for formal routing evaluation:

- Establish a held-out evaluation dataset.
- Review multilingual examples with native speakers.
- Include indirect and ambiguous requests.
- Include unsupported actions.
- Include missing and negated arguments.
- Evaluate the complete production routing prompt.
- Evaluate translation quality separately from routing accuracy.
- Measure warm and cold inference latency.
- Measure end-to-end voice response latency.
- Investigate performance as the skill catalogue grows.

Possible future candidates include specialised decision models, semantic routers and hybrid approaches.

Future evaluations should use comparable capabilities, request sets, hardware conditions and scoring criteria.

## 18. Conclusion

Hic Svnt Nexus adopted composable routing because the investigation demonstrated that different routing approaches offer different strengths.

The selected architecture preserves deterministic routing while allowing more flexible model-assisted decisions.

Qwen3.5-9B is the initial model-assisted implementation, not a permanent architectural dependency.

The architecture can incorporate future routing strategies without redesigning AgentEngine or the skill execution contract.

The objective was not to identify the perfect router.

The objective was to build a harness in which routing strategies can be implemented, measured, compared and replaced.

## 19. References

### Nexus

- [Routing architecture](../components/routing.md)
- [ADR 0010 — Composable routing](../adr/0010-composable-routing.md)
- [ADR 0011 — Prompts and model access for skills](../adr/0011-prompts-and-model-access-for-skills.md)
- [ADR 0012 — Model-assisted routing](../adr/0012-model-assisted-routing.md)
- [ADR 0013 — Inference observability and diagnostics](../adr/0013-inference-observability-and-diagnostics.md)
- [Composable routing design](../specifications/milestone-06-routing-design.md)
- [LLMRouter design](../specifications/milestone-06-llm-router-design.md)
- [EXP-019 — Tool calling with the local model](experiments/EXP-019-Tool-Calling.md)
- [EXP-021 — Generic Labels and a New Skill](experiments/EXP-021-Generic-Labels-and-a-New-Skill.md)

### Decision Routing Laboratory

- `results/leaderboard.md`
- `results/001-semantic-router-pilot/README.md`
- `results/001-gliner-pilot/README.md`
- `results/001-qwen-reference/README.md`
- `results/001-qwen-4b/README.md`
- `results/001-decision-models/README.md`
- `results/002-candidate-retrieval/README.md`
- `results/005-intent-and-arguments/README.md`

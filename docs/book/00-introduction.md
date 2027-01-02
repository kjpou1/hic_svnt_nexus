# Introduction — Looking for a Problem to Fit a Solution

Most engineering projects begin with a problem in search of a solution. This one began somewhat differently.

I wanted to delve into agent harness engineering, but not just from a theoretical perspective. Reading about architectures, studying implementations and following courses were all useful, but I needed something more tangible. I needed a real project — a playground, something I could really sink my teeth into while learning.

I also wanted to revisit the trials and tribulations of local AI and see how much things had progressed since my earlier attempts.

## My First Encounter with Agentic Programming

On September 29, 2025, Anthropic published [Effective Context Engineering for AI Agents](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents). The article caught my attention, and the following day I decided to give it a try with an existing project that processed stock market newsletters.

The implementation was relatively straightforward. A loop around a locally running language model through Ollama:

1. Provide the model with instructions and available tools.
2. Let the model decide whether to call a tool.
3. Execute the requested tool.
4. Return the result to the model.
5. Rinse and repeat.

It was all synchronous, but that wasn't a problem. I was only processing one newsletter a day, and all the examples I had come across followed that same approach.

The experience?

Painful, painful, painful.

The models took forever to process the text. Sometimes tool calls came back, sometimes they didn't. Decision routing was particularly unreliable. Experimenting with OpenAI's models was another possibility, but repeated calls during development and testing were expensive.

Looking back, I can't really blame it all on the local models. It could have been my system prompt, my implementation of the loop — although that should have been pretty much cut and dried given all the examples I had seen — my understanding of tool calling, or the fact that tool calling was still relatively new to the models I was using. It was probably a combination of things.

In November of that year, Anthropic published [Effective Harnesses for Long-Running Agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents). That same month also saw the beginnings of what would eventually become [OpenClaw](https://openclaw.ai/blog/introducing-openclaw).

Much of this passed me by.

My first attempt had left a bad taste in my mouth. The existing programmatic approach was faster and more reliable, so I stuck with it. It already incorporated LLM calls, but I treated them like any other function call, with the program controlling the flow rather than the model.

I gave the agentic approach another go in April 2026, hoping things had improved. Unfortunately, I didn't have much more luck the second time around.

## Finding My Playground

Towards the end of 2026, while thinking about my learning goals for 2027, I decided that I wanted to develop a solid grounding in agent harness engineering.

In looking for resources, I came across [*Claude Code From Source*](https://claude-code-from-source.com/) and the [Agent Harness Engineering course](https://github.com/coderonfleek/harness-course-build).

This time, I wanted to go beyond the simple tool-calling loop and develop a better understanding of the engineering that surrounds a language model.

While reading some tech news, I came across an article about repurposing an old Amazon Echo Dot to run independently of Alexa. I had several Echo Dots at home, so this immediately got my attention.

It also gave me an idea. Perhaps this was the real-world project I had been looking for to explore agent harness engineering.

The first step was to give an Echo Dot a lobotomy. But before getting ahead of myself, I needed to see whether I could actually get it working as an independent voice terminal.

After a bit of experimentation and testing, I could see that the idea had legs.

I had found my playground, with the added benefit of building something that might actually be useful in my own home.

What began as Alexa Lobotomy evolved into Hic Svnt Nexus.

Three distinct identities emerged:

- **Alexa Lobotomy** — liberating the hardware.
- **Hic Svnt Nexus** — the intelligence and agent harness.
- **Donkey** — the personality and voice companion.

Nexus is the brain. Donkey is the mouth.

## Building an Understanding, Not Just an Application

If all I wanted was a personal AI assistant, there were already projects out there I could have used. But that wasn't the point.

The objective was to understand how to build one by applying the concepts and principles of agent harness engineering to a real-world project as I was learning them.

The learning and the building would go hand in hand.

How far could I get with local models? When would it make sense to use a cloud-based model? When could I get away without using an LLM at all?

I also wanted to measure performance, reliability and cost. And when something didn't work, I wanted to know why.

From my reading, I was beginning to understand the importance of observability and evaluation in addressing these questions.

The project is built around four pillars:

- **Real-world application** — building something that serves a genuine purpose in everyday life.
- **Agent harness engineering** — studying, implementing and understanding the architecture surrounding language models.
- **Agentic engineering** — developing software collaboratively with AI agents, while retaining human ownership of architectural decisions, engineering standards, validation and acceptance criteria.
- **Evidence-driven engineering** — using experiments, measurements, testing and independent reviews to guide decisions.

These four pillars are also the foundations of this book.

## Engineering with AI

What makes this project particularly interesting to me is that I am using AI agents to help build an AI agent.

I use ChatGPT primarily as a sounding board for research, learning, architecture and reviewing what we build. Claude Code does most of the implementation work.

I'm not simply handing over a specification and waiting for the result. I'm involved throughout the process, questioning decisions, discussing alternatives and making sure I understand why we are doing things a certain way.

After all, the whole point of the project is for me to learn.

## A Living Engineering Book

On January 1, 2027, Hic Svnt Nexus became an open-source project.

This book is its engineering companion.

It brings together what we are learning from *Claude Code From Source*, the Agent Harness Engineering course and our practical experience building Nexus.

The emphasis is on understanding agent harness engineering through its application to a real-world project, drawing on the evidence collected throughout its development.

The book will evolve alongside the project.

*Hic Svnt Dracones — Here Be Dragons.*

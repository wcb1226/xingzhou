# DEV Community draft: personal memory and organizational knowledge

> Status: waiting for author approval before publishing. Suggested tags: opensource, ai, knowledgebase, collaboration. Do not post this draft before explicit confirmation.

## Title

Separating personal memory from organizational knowledge in an AI office workspace

## Body

Many AI office tools treat memory as one feature: the more the system remembers, the more useful it becomes. For a team workspace, that assumption creates a problem. A private preference, a project note, a reusable lesson, and a formal policy do not have the same owner or lifecycle.

I have been building Xingzhou, an open-source HR workspace that combines a personal AI office assistant with organizational knowledge and file collaboration. Its design separates these categories instead of putting them into one shared memory pool.

### Personal work stays personal by default

Xingzhou distinguishes three kinds of personal context:

- the requirements of the current task;
- project-specific background, decisions, and progress;
- long-term preferences that the user has explicitly confirmed.

This context helps an employee continue interrupted work. It does not automatically become team knowledge, and a personal preference does not turn into an organizational rule merely because it is used repeatedly.

When a work practice looks reusable, the system can prepare a private experience draft. Automatic capture is opt-in. The author can edit, retain, ignore, or share the draft. Other employees can only retrieve it after the author grants access.

### Reuse needs provenance, not just retrieval

Finding a lesson is only the beginning. A useful organizational memory also needs its conditions, exceptions, source, and current status.

Xingzhou lets a reader return to the original source and optionally report whether the lesson was adopted, adapted, or difficult to apply. These are different outcomes from reading or liking an item. A retrieved lesson should not be treated as evidence that it worked.

Formal policies follow a separate lifecycle. An authorized owner publishes a new version. The AI can surface conflicts and related exceptions, but it does not rewrite the policy itself. Permission checks and source provenance remain part of retrieval rather than an optional presentation detail.

### File delivery and shared-drive access have different rules

A file delivery answers: which version was sent to whom, and what is its read, confirmation, and completion status? Its recipient snapshot belongs to that delivery.

A shared-drive grant answers a different question: who can download this file now? A direct group grant follows current group membership. A new member can download an existing file, while leaving the group removes that source of access. Every download chunk is authorized on the server.

Uploading a file to the shared drive does not automatically send it to AI or add it to the organizational knowledge base. This boundary is deliberate: file availability, model access, and organizational sharing are separate decisions.

### A fictional workflow

Consider an employee preparing a training program. Their work is interrupted, and project memory helps them resume later. They turn a useful scheduling practice into a private draft, add its conditions and exceptions, and choose to share it.

A colleague retrieves that lesson alongside the relevant formal policy, checks the sources, and adapts the approach. The first employee sends schedule V1 to the project group with separate read, confirmation, and completion states. A longer-lived training document is placed in the shared drive with group-based download access.

This is a fictional product walkthrough, not a customer story or a claim of production validation.

### What is implemented and what remains open

The public repository contains the RC.15 source snapshot, a user guide, a full fictional walkthrough, and a shared-drive technical case study. The shared-drive module has 11 permission tests and a client syntax check. Those results apply to that module, not to an end-to-end production validation of the entire product.

A complete deployment also requires PostgreSQL, WeKnora, Redis, Neo4j, Graphiti, HTTPS, a model egress gateway, and backup and recovery arrangements. Real-model behavior, managed-device installation, the desktop sandbox, WPS integration, and business concurrency still need validation. Connecting HR platforms through DSH plugins is a future direction, not an existing integration.

Project and walkthrough:

https://github.com/wcb1226/xingzhou

https://github.com/wcb1226/xingzhou/blob/main/docs/PRODUCT-DEMO.md

I would especially like feedback from people designing AI office tools: does this separation between personal memory, organizational knowledge, and file permissions match the boundaries you need in practice?

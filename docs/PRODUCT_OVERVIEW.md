# HCloudPolicyDesk: product overview

**First-pass triage for HR, Finance and IT requests. Grounded in your policies, run on your own infrastructure,
with a human making the final decision.**

## The problem
Shared-service teams spend hours a week reading internal requests, looking up the right policy, working out who
owns the request, and writing the same answers again. Responses are slow and inconsistent, and the policy that
applies is rarely quoted.

## What HCloudPolicyDesk does
1. **Routes** each request to HR, Finance or IT Support. If the request is vague, it asks one clarifying question.
2. **Retrieves** the exact policy sections for that department.
3. **Checks** the request against the policy, line by line for expense claims: nightly hotel rate, daily meal
   allowance, receipt rules, approval level.
4. **Recommends** an action with citations, and flags anything the policies can't answer for a human.

## Why customers can trust it
* **No invented numbers.** Every limit is read from your policy text, and a verification step blocks any figure
  that isn't there.
* **Human in the loop.** HCloudPolicyDesk never approves. Each output is a recommendation with status *Pending review*
  or *Flagged for human review*.
* **Your data stays with you.** Open-weight models run on your own AWS account, with no third-party AI API.
* **Configurable escalation.** Complaints, legal matters, procurement and compensation go to a person, by rules
  your team edits in a simple file.
* **Auditable.** Every request, routing decision and recommendation is logged.

## Deployment
* One EC2 instance for the models, the app on any server or container, policies in S3. Setup is a single script.
* New policies: drop in a PDF and click *Rebuild knowledge base*.
* Model upgrades are one configuration change (e.g. a larger model on a GPU instance).

## What's measured
Routing accuracy, retrieval quality, answer correctness, correct escalation and latency, from a built-in
evaluation tab on your own labelled requests.

## Roadmap (suggested)
SSO in front of the app · persistent conversation store · ticketing integration (Jira / ServiceNow) ·
an approver queue for *Pending review* items · per-department dashboards · more policy domains.

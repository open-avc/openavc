# AI Assistant: What Is Sent and Kept

The AI assistant is part of OpenAVC Cloud. It runs in the Programmer of a system paired to a
cloud account, and only when someone opens it and asks something. A system that is not paired,
or where nobody uses the assistant, sends nothing to an AI provider. This page covers what is
sent, to whom, what is kept, and how changes it makes can be undone. How usage is measured is in
[How AI Usage Works](how-ai-usage-works.md).

## What is sent to Anthropic

The assistant runs on Anthropic's Claude API. Each request sends Anthropic:

- The conversation so far: your messages and the assistant's replies.
- An overview of the project: device names, drivers and addresses, device groups, variables,
  macros and their triggers, pages, and scripts.
- Whatever is read from or done on the system while answering: device details and states, a
  macro, page, script or driver, recent log lines, and the result of each change or command.

What is never sent:

- Device logins saved on the system (OpenAVC 0.40.0 and later). The assistant cannot read,
  enter or change one: logins are entered on the device's page in the Programmer. Plugin logins
  are shown to it as `***`.
- The Programmer password or API key, and the system's cloud key.
- A login or key the system holds, four characters or longer, where something the assistant
  reads repeats it: a log line, a device's state, a plugin's settings. It is shown as `***`, and
  so is a value a driver keeps in a device's state under a login's name, such as a session token,
  unless the driver marks it as no secret.

One exception on 0.40.0: a stream key, password or PIN typed into a macro step or a control's
action is saved in the project, so the assistant can read it with the macro or the page that
holds it. From 0.41.0 it stays on the system too.

Anything typed into the conversation is sent as typed, a password included. The assistant is
instructed never to ask for a login in the chat.

## What Anthropic does with it

Under Anthropic's terms for its API, inputs and outputs are not used to train its models, and
Anthropic deletes them within 30 days, unless it must keep them longer to enforce its usage
policy or to comply with the law. See Anthropic's
[data retention](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)
and [model training](https://privacy.claude.com/en/articles/7996868-is-my-data-used-for-model-training)
pages. Anthropic is listed among OpenAVC's service providers in the
[privacy policy](https://openavc.com/privacy).

## What OpenAVC keeps

- **Conversations:** your messages, the replies, and what was read from and changed on the
  system to answer them, so you can come back to a conversation. Each is kept until someone
  deletes it from the AI Assistant's conversation list in the Programmer, or the account is
  deleted. When a person is removed from an account, their conversations are deleted 30 days
  later.
- **Usage records:** the tokens and cost of each request, kept 24 months, for billing and usage
  limits.

Both are included in the account's data export (**My Account > Your data** in the portal).
Everything else OpenAVC Cloud keeps is in
[OpenAVC Cloud Security and Data Handling](cloud-security-and-data.md).

## Who can use it

Anyone who can open that system's Programmer, on site or through remote access from the portal.

## Changes it makes

The assistant uses the same actions an administrator has in the Programmer: it edits the
project, sends device commands, writes scripts, and installs drivers and plugins. Each action is
recorded in the conversation. Before the assistant's first change, the system takes a project
backup named "Before AI changes". Changes that follow within five minutes of each other share that
backup, whichever conversation they come from; once five minutes pass with no change from the
assistant, its next change takes a new one. It is in the **Backups** list at the bottom of the
Program view and restores like any other. If that backup cannot be saved, the change is still
made, the assistant is told that no backup was saved, and the system tries again before its next
change.

## Turning it off

Leave the system unpaired, or don't use the assistant. Nothing is sent to Anthropic until someone
asks it something.

## Related

- [AI Assistant](cloud-ai-assistant.md): using it, what it can change, and undoing a change
- [Security Overview](security-overview.md): what each part of OpenAVC is trusted with
- [How AI Usage Works](how-ai-usage-works.md)
- [OpenAVC Cloud Security and Data Handling](cloud-security-and-data.md)
- [Network & Security Cut Sheet](it-network-guide.md): what the cloud can do on a paired system

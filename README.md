# Noca Voice

Talk to your Mac. Hold a key, say what you want, and the answer appears by the notch.

Noca Voice is an open-source take on OpenAI's Skydive: you speak, and the Mac does it. It uses the Claude Code login already on the machine. It reads text and buttons, and it does not watch the screen the way Skydive does.

https://github.com/user-attachments/assets/c75e6636-96ac-479c-9c8d-6b90a71165ca

*Concept demo (simulated Mac screens).*

This is not an NVIDIA product, and it is not made by OpenAI. Noca Voice is an independent Mac app. It is not NVIDIA NOCA, Nemo, or any other NVIDIA project. MIT licensed.

## You need

- A Mac with an Apple chip (M1 or newer) and macOS 14 or newer
- [Claude Code](https://claude.com/claude-code), signed in with **your own** Claude account
- Optional: [Wispr Flow](https://wisprflow.ai) for more accurate dictation. Without it, Apple's speech recognition is used.

## Install

Open Terminal and run:

    git clone https://github.com/kavyawadhwa134/noca-voice.git ~/NocaVoice
    sh ~/NocaVoice/install.sh

Or download the ZIP, unzip it, and run `sh` followed by the path to `install.sh`.

If it says something is missing, install that and run the line again.

## Permissions

macOS asks for these the first time. All of them are in System Settings, Privacy & Security.

- **Microphone** and **Speech Recognition**: to hear you
- **Accessibility**: for the talk key, and to click and type in apps. Turn on Noca Voice, then quit and reopen it.
- **Automation, Safari**: to open tabs and read pages

## Use

- **Hold right Option**, talk, let go.
- **Control + Option + N** turns hands-free listening on and off.
- Say "stop" to cancel a task.
- Try: "open Calculator", "volume 30", "what is the capital of Japan", "find my CV", "search Wikipedia for tea".
- Check email: "check my email" (opens unread Gmail in Safari and summarizes what's unread).
- Make a sheet: "make a sheet: milk 60 rupees, two breads 45 each, eggs 90" (shows the items and total, waits for "approve", then saves an `.xlsx` file on the Desktop and opens it).
- Make a routine: "make a routine called start work that opens Gmail and Google Calendar".

## Know before you use it

- It can act in any app or website you are signed in to. Before it sends, buys, deletes or changes something, it shows the question
  by the notch and waits for you to say **"approve"**. Silence or anything else means no. It decides what needs approval mostly by the
  words on a button, so it can miss one. It can also mishear you.
- What you say, and the pages, app text and file names it reads for a task, go to Anthropic. With Wispr Flow, your voice goes there too.
- Tasks count towards your own Claude usage.

## Remove

Quit it from the menu bar icon, then delete `~/Applications/Noca Voice.app` and `~/Library/Application Support/NocaVoice`.

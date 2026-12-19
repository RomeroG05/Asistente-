# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React (requested by the user) + Vite + TypeScript, built to static files in `dist/` and served by the local Python daemon (`hub.py`, aiohttp) at http://127.0.0.1:8765. Opened as a Microsoft Edge app window (`--app`, maximized) on the primary laptop monitor.

## Users

One person: the owner of this Windows 11 laptop, a Spanish speaker, talking to a personal voice assistant called JARVIS at their desk. They summon it by clapping twice; the HUD appears while they converse by voice and is closed or minimized afterwards.

## Product Purpose

A visual companion for the voice assistant. It makes the invisible voice loop legible: whether Jarvis is asleep, listening, transcribing, thinking (or searching the web) or speaking; what it heard; what it is answering, streamed as it speaks; and which real actions it executed on the PC. It also offers a typed fallback (text input) and a manual wake button. Success: at a glance the user knows what Jarvis is doing and whether it understood them, without reading a log.

## Positioning

The assistant actually acts on the machine (opens apps, controls music, plays Spotify tracks) and the HUD is the receipt for those actions, not decoration. It runs locally, speaks with Microsoft's free neural voice (es-ES-AlvaroNeural), and uses Claude Code as its brain (local Ollama model as fallback).

## Operating Context

- Wake: two claps -> Spotify starts "Back In Black" maximized on the right-hand monitor -> music is ducked -> Jarvis greets "¿Sí, señor?" -> conversation by voice until silence or goodbye.
- The HUD opens on the primary (laptop) monitor when Jarvis wakes, if it is not already open.
- Room may have loud music playing; the user glances at the HUD from conversational distance, often not touching the keyboard.
- Laptop: RTX 4050 6 GB, 1920x1200 primary at 125% scaling; secondary monitor 1024x768 on the right.

## Capabilities and Constraints

- Live WebSocket events from `ws://127.0.0.1:8765/ws`: `hello` (snapshot + recent history), `state` (starting | sleeping | waking | listening | transcribing | thinking | speaking, with optional detail such as "buscando en la web" and active brain), `level` (0..1 audio level, source in|out, ~20 Hz), `user` (transcribed or typed text), `assistant_delta` / `assistant_done`, `action` (kind, label, ok, detail), `music` (title, open, playing), `stats` (cpu, ram, gpu, vram, gpu_temp, battery).
- Commands to the daemon: `wake`, `sleep`, `text` (typed prompt), `media` (play | pausa | siguiente | anterior).
- Panels confirmed by the user: system (CPU/RAM/GPU), current music with transport controls, log of executed actions. Clock/date was not requested.
- Interface language: Spanish.
- Must keep working when the daemon is offline or restarting (reconnect, clear offline state).

## Brand Commitments

- The user asked for an interface "tipo Jarvis": the HUD from the Iron Man films is the explicit reference. It must evoke that world without copying Marvel/Stark logos, names or trademarked assets.
- Assistant persona: JARVIS, addresses the user as "señor", cordial and slightly British.

## Evidence on Hand

- Real runtime data only (live events). No fabricated metrics, users or testimonials.
- No logo or brand assets exist.

## Product Principles

1. State first: the assistant's current state must be unmistakable from across the desk.
2. Actions are receipts: every real action shows up, with failures as visible as successes.
3. Voice-first, keyboard-optional: nothing requires the keyboard; typing is a fallback.
4. Calm when idle, alive when engaged: motion tracks real audio and state, never loops for its own sake.

## Accessibility & Inclusion

Honor `prefers-reduced-motion` (the orb degrades to static state changes). State must not be communicated by color alone (always paired with a Spanish label).

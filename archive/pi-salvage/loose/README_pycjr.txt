No other mandatory features. The stock emulator is complete for its declared scope: verified text, shifted symbols, raw scancodes, arrows, navigation, F1–F12, Ctrl+Break (Fn+B), and stdin passthrough. Numpad −/+ remains optional and should stay deferred unless needed; stateful make/break and typematic are explicitly out of scope.

One operational requirement is already part of the stdin design but deserves a place in the README: **terminal restore on exit**. That is mandatory, not optional.

---

## README.md

```markdown
# pycjr

Send keystrokes from a Raspberry Pi to an IBM PCjr over infrared.

## Setup

On the Pi:

```bash
sudo apt install pigpio python3-pigpio
sudo pigpiod
```

The IR LED is on GPIO 2.

## Usage

All commands need pigpiod running.

```bash
python pycjr.py --char h            # send one character
python pycjr.py --text "Hello!"     # send text, 50 chars/sec
python pycjr.py --scan 48           # send raw scancode, hex (Up)
python pycjr.py --escape 1b5b41     # send ANSI escape sequence (Up)
python pycjr.py --ctrl-break        # send PCjr Ctrl+Break (Fn+B)
python pycjr.py --stdin             # interactive passthrough
```

`--stdin` puts the local terminal in raw mode. Ctrl+C exits the
passthrough locally and does **not** send Ctrl+Break to the PCjr.

## PCjr side

For text and scancode tests, use a BASIC program that reads `INKEY$`.
For exact extended-key observation, use a receiver that prints each
byte returned by `INKEY$`; extended keys arrive as two bytes,
the first being `0`.

## Limits

- Stock keyboard protocol only.
- Uppercase and symbols use Shift, not Caps Lock.
- No typematic auto-repeat.
- No custom high-speed encoding.
```

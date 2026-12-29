# Project Boop

Boop is a robot head that moves its jaw and eyelids to live singing (Raspberry Pi 5, PCA9685 servo board, MG90S servos).

## Do not change boop_v2.py

`boop_v2.py` is the tested, working base code. Do not edit it, including its comments, formatting and debug options, unless the owners explicitly ask for a change to it. Suggest changes in words first. If they ask for one, change only what they asked for.

To check that it is still the original:

```bash
echo "f8664a7e991ac55e8873de4ed4c558cf770eeb4a77b15130bc8e5a7f2cb0a58d  boop_v2.py" | sha256sum -c
```

If the owners approve a change, update this checksum in the same commit.

## Hardware notes

- Channel 0: jaw. Channel 1: a second jaw servo, mirrored, used only on the test rig. The final head has one jaw servo, so channel 1 stays empty.
- Channel 2: eyelid.
- The final jaw opens 25 degrees at most. The code's default `--open-us 1820` is about 29 degrees on a typical MG90S, so start the final head at `--open-us 1750`. That is a command-line option and needs no code change.

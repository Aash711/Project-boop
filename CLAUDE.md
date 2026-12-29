# Project Boop

Boop is a robot head that moves its jaw and eyelids to live singing (Raspberry Pi 5, PCA9685 servo board, MG90S servos).

## Do not change boop_v2.py

`boop_v2.py` is the tested, working base code. Do not edit it, including its comments, formatting and debug options, unless the owners explicitly ask for a change to it. Suggest changes in words first. If they ask for one, change only what they asked for.

To check that it is still the original:

```bash
echo "f8664a7e991ac55e8873de4ed4c558cf770eeb4a77b15130bc8e5a7f2cb0a58d  boop_v2.py" | sha256sum -c
```

If the owners approve a change, update this checksum in the same commit.

## boop_v3.py

`boop_v3.py` drives the final head: one jaw servo, two eyelids, neck, gaze and eye lights. New work goes here, not in v2. Its singing detection and jaw movement are meant to match v2 exactly. It has been tested only against a simulated servo board, so treat it as unproven until the owners have run it on the head.

`boop_head.txt` holds the head's servo limits. Its numbers are estimates until the owners replace them with measured ones, which must then be kept.

Never let the drums or bass move the mouth. Only the neck may follow the beat.

## Wiring of the final head

| Channel | Part |
|---|---|
| 0 | Jaw |
| 1 | Empty. v2 sends it a mirrored jaw signal, for the two-servo test rig |
| 2 | Right eyelid |
| 3 | Left eyelid |
| 4 | Neck turn |
| 5, 6 | Right and left neck tilt. Together they nod, opposite they roll |
| 7 | Gaze |
| 8 to 13 | Eye lights: on when the channel is LOW |

- The jaw opens 25 degrees at most, and its tails meet the deck at about 26.5.
- The tilt arms must stay within 30 degrees of level.
- "Right" is the right-hand side as you face Boop.
- v2's default jaw and eyelid settings do not suit the final head. Use v3 there.

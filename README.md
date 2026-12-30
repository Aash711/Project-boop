# Things we make at home

Two projects, both run by a Raspberry Pi.

## [Project Aina](Project%20Aina/README.md): a party wall

A small pixel screen that spins the record you're playing, spots the planes flying over, reminds you about the bins, and lets guests join in from their phones.

[![Three pixel screens playing scenes from the wall](Project%20Aina/docs/images/hero.gif)](Project%20Aina/README.md)

**[Take a look](Project%20Aina/README.md)** · **[Every scene](Project%20Aina/docs/SCENES.md)** · **[Build your own](Project%20Aina/GUIDE.md)**

## Boop: a robot head that sings along

Boop listens to music, works out when somebody is singing, and moves its jaw and eyelids to match. It runs on a Raspberry Pi 5 with a PCA9685 servo board and MG90S servos.

| File | What it is |
|---|---|
| [boop_v2.py](boop_v2.py) | The tested version. Moves the jaw and eyelids. |
| [boop_v3.py](boop_v3.py) | For the final head: adds the neck, the gaze, the eye lights and separate eyelids. Not yet proven on the real head. |
| [boop_head.txt](boop_head.txt) | The safe limits of each servo. The numbers are estimates until they're measured. |

Each program starts with an explanation of how it works.

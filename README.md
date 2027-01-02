# Things we make at home

Three projects. Two run on a Raspberry Pi and one on an iPad.

## [Project Aina](Project%20Aina/README.md): a party wall

A small pixel screen that spins the record you're playing, spots the planes flying over, reminds you about the bins, and lets guests join in from their phones.

[![Three pixel screens playing scenes from the wall](Project%20Aina/docs/images/hero.gif)](Project%20Aina/README.md)

**[Take a look](Project%20Aina/README.md)** · **[Every scene](Project%20Aina/docs/SCENES.md)** · **[Build your own](Project%20Aina/GUIDE.md)**

## [Project Flash](Project%20Flash/README.md): a race engineer

An iPad that listens to F1 25 as you play, finds where you lose time, and tells you what to change. It talks, and you can ask it questions.

[![The live race screen](Project%20Flash/docs/images/live.png)](Project%20Flash/README.md)

**[Take a look](Project%20Flash/README.md)** · **[Set it up](Project%20Flash/GUIDE.md)** · **[What you can say](Project%20Flash/docs/ENGINEER.md)**

## Boop: a robot head that sings along

Boop listens to music, works out when somebody is singing, and moves its jaw and eyelids to match. It runs on a Raspberry Pi 5 with a PCA9685 servo board and MG90S servos.

| File | What it is |
|---|---|
| [boop_v2.py](boop_v2.py) | The tested version. Moves the jaw and eyelids. |
| [boop_v3.py](boop_v3.py) | For the final head: adds the neck, the gaze, the eye lights and separate eyelids. Not yet proven on the real head. |
| [boop_head.txt](boop_head.txt) | The safe limits of each servo. The numbers are estimates until they're measured. |

Each program starts with an explanation of how it works.

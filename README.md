# Home Helper

Ask your fridge, oven or washing machine a question, or show it a photo. Home Helper tells you where food goes and how long it keeps, how hot and how long to cook it, and how to wash your clothes. The AI runs on your own computer through [Ollama](https://ollama.com), so your photos and questions stay there.

![The home screen: a steel fridge, an oven and a washing machine side by side](docs/home.png)

## What it does

You pick an appliance and ask. The answer sets the machine: the temperature shows up on the oven's display, the fridge opens, and the drum turns while the AI is thinking.

A photo of a care label gives you the wash settings:

![A photo of a wool care label with the wash settings next to it](docs/washer-label.png)

A photo of several foods gives you the storage advice for each one:

![A fridge drawer full of fruit with storage times for each fruit](docs/fridge-photo.png)

It also works on a narrow screen and has a dark mode.

<p><img src="docs/phone-home.png" width="240" alt="Home screen in a narrow window"> <img src="docs/phone-oven.png" width="240" alt="Oven answer in a narrow window"></p>

![The home screen in dark mode](docs/home-dark.png)

## Run it

You need Python 3.9 or newer and Ollama. There are no Python packages to install.

```
ollama pull qwen3.5:2b
python server.py
```

Then open the address it prints, normally http://localhost:8000. If another program is using that port, Home Helper takes the next free one and tells you.

You can change three things with environment variables: `HOME_HELPER_MODEL` (use a specific Ollama model), `HOME_HELPER_PORT`, and `OLLAMA_URL`.

## How it answers

Small models are quick but they mix facts up. In early tests this one gave chicken pieces the cooking time of a whole chicken. So the work is split:

1. The model names what is in the photo, for example "raw chicken pieces". Questions that aren't in English go through the same step, so Arabic and Turkish questions find the same facts.
2. `server.py` looks those things up in `facts.py`, a short list of storage times, cooking times and wash settings.
3. The model writes the answer using only the matching facts, and Ollama limits the settings to the values those facts allow. When there are several items, the facts are shown word for word.

If there is no fact for something, the page says so.

## Speed

Measured on a laptop with an RTX 3050 (4 GB), with the model already loaded:

| | First version | Now |
|---|---|---|
| Photo question | about 17 s at best | 4 to 6 s |
| Writing speed | 6 tokens/s | 35 to 50 tokens/s |
| First sign of an answer | at the very end | after 2 to 4 s |

Typed questions now take about 3 seconds.

The first version used a 6 GB model that didn't fit on the graphics card. It also reached Ollama through `localhost`, which cost about 2 seconds per call in Python on Windows. The first question after starting takes longer, around 20 seconds, while the model loads. If another program is using the graphics card at the same time, expect that wait again.

## Files

- `server.py`: the web server and everything that talks to Ollama
- `facts.py`: the storage, cooking and washing facts
- `home-helper.html`: the whole interface
- `test_server.py`: the tests. Run `python -m unittest`. They use a stand-in for Ollama, so no model is needed.

## Limits

The AI can misread a photo, so check the "I can see" line above the answer. The food times are general guidance. When something smells or looks wrong, throw it away.

## Photo credits

The test photos in the screenshots come from Wikimedia Commons: [fruit drawer](https://commons.wikimedia.org/wiki/File:Fruits_in_Refrigerator_Bin.jpg) by Alabama Extension (CC0) and [care label](https://commons.wikimedia.org/wiki/File:Label_with_care_symbols.JPG) by Elkagye (public domain).

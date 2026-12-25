# HSK Storybook | Learn Chinese Offline

Turn your **[FoloToy AI Passport](https://github.com/FoloToy/ai-passport)** into a pocket-sized Chinese learning device, even if you’re starting from scratch. Connect it to your computer with a USB data cable, choose a study buddy, pick your books, and personalize your cover. Once setup is complete, unplug the device and study offline.

Download the single HTML file below and open it in **Chrome or Edge on your computer**. No installation or internet connection is needed after the download.

<a href="https://github.com/Jossstar/HSK-Storybook/releases/latest/download/HSK-Storybook.html"><img src="docs/images/download.png" width="348" alt="Download HSK Storybook for offline setup (HTML)"></a>

[First-time setup](#setup) · [Customize cover](#cover) · [Sync learning materials](#books) · [Buttons and screens](#hardware) · [Troubleshooting](#troubleshooting)

## What can you learn?

Start with a sentence like “Hoot loves to read Chinese books.” Use the illustration to guess what the Chinese sentence means, read it aloud with the help of pinyin, then listen to the recording on your device.

Want to try a few sentences first? Open **Sync learning materials** and drag the **Sentence** slider on the right. You don’t need to connect a device to preview the cards.

- **4 study buddies:** Hoot, Judy, Xiaolin, and Peter. Click any illustration below your buddy to enlarge it.
- **28 books with audio:** Each buddy has a version of all 28 books. That’s 112 versions in total. Choose 1–4 books at a time in the order you want to study.
- **Starter bookshelf:** Join Hoot for HSK 1 books 101–104. Each book has 60 sentences, for a total of 240.

![Four study buddies and illustrations on the left, with the starter bookshelf and a flashcard showing Chinese, pinyin, and English on the right](docs/images/shelf.png)

<a id="setup"></a>

## 1. First-time setup

Use a compatible **FoloToy AI Passport** (ESP32-C3, 8 MiB flash, 240 × 320 portrait display). Use a USB cable that supports data transfer, not just charging. Connect only the device you want to set up.

> [!WARNING]
> First-time setup overwrites the existing system and learning materials. There is no automatic backup, and you may lose your progress. If HSK Storybook is already installed, skip to [Customize cover](#cover) or [Sync learning materials](#books).

![First-time setup tab with the Set up device button below the instructions on the right](docs/images/setup.png)

1. **Choose your first books.** Stay on this tab to use the four starter books. To start with different books, select them under **Sync learning materials**, then return to **First-time setup** without clicking the update button.
2. Click **Set up device**. If your browser lists serial ports, select your device and click **Connect**.
3. Wait for the compatibility check. Verify the device and read the overwrite warning before confirming. Keep the device plugged in and the page open. Don’t refresh the page during installation, verification, or restart.
4. When you see **Update complete. Device started.**, you’re ready to study. To add your own cover, continue below.

<a id="cover"></a>

## 2. Customize cover

![Photo, name, and cropping controls on the left, with a preview of the cover and the Update cover button on the right](docs/images/editor.png)

1. Click **Choose photo** and select a JPG, PNG, or WebP image. Click **Remove photo** to clear your selection.
2. Replace the sample names with your own. Use **Show name in your language** and **Show Chinese name** to choose which names appear. If you don’t have a Chinese name, uncheck the second box.
3. Watch **Device preview** as you adjust **Zoom**. Use **Horizontal focus** and **Vertical focus** to center your photo.
4. Check your photo and names, then click **Update cover**. Only the cover changes. Your books, audio, and progress stay intact.

<a id="books"></a>

## 3. Sync learning materials

**Choose your buddy first.** Switching buddies resets your selection to the four recommended books.

Scroll to **Choose vocabulary books**. Click a selected book to remove it, then choose books in the order you want to study. The labels `#1`, `#2`, and so on show the reading order. If you already have four books selected, remove one before adding another.

![Books 101 and 103 selected, with 120 sentences in total and the update button on the right](docs/images/books.png)

Check the titles and order under **Your bookshelf**, then click **Update study buddy and books**. Syncing **replaces the entire bookshelf**, so select every book you want to keep. Your cover and study progress stay intact.

<a id="hardware"></a>

## Buttons and screens

![Device guide showing the power button on the left, Up, Down, and OK on the right, and how to use eight study screens](docs/images/HSK-Storybook.png)

## Troubleshooting

| What you see | What to do |
| --- | --- |
| **Preview only** or no serial port listed | Open the downloaded HTML file in desktop Chrome or Edge. Check that your cable supports data transfer and close any other apps or tabs using the device. |
| **This device is already initialized** | Setup is already complete. Nothing was overwritten. Go straight to **Customize cover** or **Sync learning materials**. |
| **Startup not confirmed** at 100% | The device passed verification, but the browser couldn’t confirm that it restarted. Check the device screen before trying again. |

For more help with setup, covers, book selection, and troubleshooting, see the [detailed user guide (in Chinese)](docs/使用指南.md).

---

## License and credits

Original code and documentation are available under the [MIT License](LICENSE). The firmware retains [FoloToy’s original license notice](firmware/LICENSE). Fonts are licensed under the [SIL Open Font License 1.1](firmware/assets/fonts/OFL.txt). Third-party components retain their respective licenses. This project’s MIT License does not cover trademarks, university emblems, character artwork, voice recordings, or teaching materials.

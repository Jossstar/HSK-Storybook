# HSK Storybook｜随身汉语学习机

把 **FoloToy AI Passport** 变成一台离线汉语学习机。选一个学习伙伴，配好今天要学的词书，再做一张带照片和双语姓名的封面。拔掉数据线，就能在设备上看插画、读汉字和拼音、查英文释义、听配音、复习生词。

<a href="https://github.com/Jossstar/HSK-Storybook/releases/latest/download/HSK-Storybook.html"><img src="docs/images/download.png" width="348" alt="下载完整离线配置网页 · Download HSK Storybook HTML"></a>

**只下载这一个文件就够了。** 用电脑上的 Chrome 或 Edge 打开 `HSK-Storybook.html`（约 108 MiB）。不用安装软件、下载源码或启动服务器。收到群文件也请先保存到电脑，不要在群聊里预览。

**Quick start:** Open the downloaded HTML in desktop Chrome or Edge. Connect your compatible device with a USB data cable. For a new device, choose **First-time setup → Set up device**. Setup overwrites the original system without a backup. Already set up? Go straight to **Customize cover** or **Sync learning materials**.

[首次安装](#setup) · [制作封面](#cover) · [选伙伴与词书](#books) · [详细使用指南与故障排查](docs/使用指南.md)

## 可以学什么？

从「胡特爱读汉语书。」这样的例句开始，看插画猜意思，对照拼音试着朗读，再听设备上的配音。想先看看难度？不用接设备，直接打开 **Sync learning materials**，拖动右侧的 **Sentence** 滑块就能翻看例句。

- **4 位伙伴**：胡特、朱迪、小林、彼得。点击角色下方的小图可以放大看插画。
- **28 册有声词书**：每位伙伴都有同一套 28 册，共 112 个角色版本。一次带走 1–4 册，按你选的顺序学习。
- **默认书单**：胡特陪你学习 HSK 1 的 101–104 册，每册 60 句，共 240 句。

![学习材料页：左侧是四位伙伴和插画，右侧是默认四册书单及中英例句、拼音预览](docs/images/shelf.png)

<a id="setup"></a>
## 1. First-time setup｜第一次安装

适用于兼容的 **FoloToy AI Passport（ESP32-C3、8 MiB、240 × 320 竖屏）**。准备一根能传输数据的 USB 线，只连接要配置的那台设备。

> [!WARNING]
> 首次安装会覆盖原系统和学习材料，不会自动备份，原有进度可能丢失。已装好 HSK Storybook 的同学，请直接看第 2 或第 3 节。

![首次安装页：右侧说明下方是 Set up device 按钮](docs/images/setup.png)

1. **决定第一批学什么。** 用默认四册就留在本页。想换书，先去第三页选好，再切回本页，不要提前点更新。
2. 点击右侧 **Set up device**。浏览器弹出串口列表时，选中学习机，点击「连接」。
3. 等兼容性检查结束，核对设备和覆盖提示后再确认。写入、校验和重启期间不要拔线、刷新或关页。
4. 看到 **Update complete. Device started.** 就可以开始学习。想换成个人封面，接着看下一节。

<a id="cover"></a>
## 2. Customize cover｜换照片和姓名

![封面页：左侧选照片、填写双语姓名及调整裁剪，右侧预览工牌并更新](docs/images/editor.png)

1. 点 **Choose photo** 选择 JPG、PNG 或 WebP。想重新选，点 **Remove photo** 移除当前照片。
2. 把示例姓名改成自己的。**Show name in your language** 显示母语姓名，**Show Chinese name** 显示中文名。没有中文名？取消第二项即可。
3. 看着右侧 **Device preview** 调整构图。用 **Zoom** 调大小，再用 **Horizontal focus** 和 **Vertical focus** 左右、上下调整取景。
4. 检查照片和姓名，点击 **Update cover**。只替换封面，不动词书、音频和进度。

<a id="books"></a>
## 3. Sync learning materials｜换伙伴、换书、调整顺序

**先选伙伴，再选书。** 切换伙伴会重置为推荐四册。向下滚动到 **Choose vocabulary books**，点击已选的书取消选择，再按学习顺序点选想要的书。卡片上的 `#1`、`#2` 是顺序。选满四册后，先取消一本，其他书才可以点。

![书单示例：只勾选 101 和 103，右侧显示两册共 120 句及更新按钮](docs/images/books.png)

**照着试一次：只带 101 和 103 两册。**

1. 点击 **Select 4 recommended books** 恢复推荐书单，然后分别点 **102** 和 **104** 取消选择。
2. 在 **Your bookshelf** 确认显示 `Book 101 → Book 103`，共 **120 句**。用 **Flashcard preview** 切换书册，拖动滑块抽看几句。
3. 等容量检查完成，点击 **Update study buddy and books**。这会用当前书单**替换整套旧书单**，保留系统、个人封面和学习记录。想保留的书也要勾选。

> 日常更新可能直接开始写入，没有第二次确认。请先核对预览，等设备启动后再拔线。

## 遇到问题？

| 看到的情况 | 怎么做 |
| --- | --- |
| **Preview only** 或没有串口可选 | 用桌面 Chrome / Edge 打开完整文件，检查数据线，关闭占用设备的其他窗口。 |
| **This device is already initialized** | 设备已经装好，没有重复写入。直接换封面或换书即可。 |
| 显示 100%，但提示 **Startup not confirmed** | 写入已通过校验，但网页没确认启动。先看设备屏幕，不要急着重装。 |

更多说明见[详细使用指南](docs/使用指南.md)，包括如何重新排序、处理灰色按钮和判断写入结果。

---

原创代码与文档采用 [MIT 许可](LICENSE)。固件保留 [FoloToy 原始声明](firmware/LICENSE)，字体遵循 [SIL OFL 1.1](firmware/assets/fonts/OFL.txt)。第三方组件遵循各自许可；商标、校徽、角色插画、配音和教学素材不在本项目 MIT 授权范围内。

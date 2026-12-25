# HSK Storybook

面向留学生的离线汉语学习机。使用电脑选择学习伙伴、搭配 1–4 册词书并制作个人封面。同步完成后，学习者可以断开电脑，在设备上阅读中文例句、查看拼音和英文释义、听配音并复习生词。

## [Download & flash · 下载完整离线烧录网页](https://github.com/Jossstar/HSK-Storybook/releases/latest/download/HSK-Storybook.html)

**No installation required.** Download the HTML file, open it in desktop Chrome or Edge, connect the device with a USB data cable, then choose **First-time setup → Set up device**. Select the device in the browser and confirm the installation. Keep it connected until verification finishes. Setup overwrites the original system.

1. 点击上方链接，下载并用电脑上的 Chrome 或 Edge 打开 `HSK-Storybook.html`。不要用群聊内置预览。无需安装开发工具或启动服务器。
2. 用 USB 数据线连接兼容设备。首次使用选择 **First-time setup → Set up device**，授权串口，核对设备后确认写入。初始化会覆盖原系统，没有自动备份。
3. 等待写入、校验和重启。已初始化的设备换书或改封面时，请直接使用对应栏目。

离线网页包含固件、工牌模板、4 个角色、每个角色 28 册带配音的词书（共 112 份角色版本）。一次选择一个角色和 1–4 册。可将同一个 HTML 文件转发给同学。素材不适用源码 MIT 许可。

**开发者注意**：GitHub 的 Source code 压缩包只含源码。完整烧录版在 [Releases](https://github.com/Jossstar/HSK-Storybook/releases)。准备好本地资源并构建网页后，可执行 `python tools/offline.py HSK-Storybook.html` 生成单文件版。

[系统架构与数据流](docs/ARCHITECTURE.md) · [本地操作手册](docs/15-V2本地操作手册.md) · [分区定义](layout/v2_layout.json)

## 三个入口

网页使用英文指引，角色名和例句保留中文。

| 入口 | 用途 | 何时使用 |
| --- | --- | --- |
| First-time setup | 检查设备兼容性，安装系统与首批学习资源 | 首次配置兼容设备 |
| Customize cover | 裁剪头像、填写姓名并预览工牌 | 更换个人封面 |
| Sync learning materials | 选择角色和词书，预览例句并同步 | 日常换书、换角色 |

> 首次初始化会覆盖原系统和资源，不自动备份，原有进度可能丢失。日常更新请使用后两个入口，不要重复初始化。

## 从源码开始

目标硬件为 FoloToy AI Passport：ESP32-C3、8 MiB Flash、无 PSRAM、240 × 320 竖屏。主机需要 Python 3.10+ 和 Node.js 22+。以下命令从仓库根目录执行，无需连接设备。

```sh
npm --prefix web ci
npm --prefix web run build
npm --prefix web test
python -B tools/layout_v2.py --check
```

先构建再测试，构建会生成浏览器使用的串口和校验依赖。测试覆盖封面像素转换、裁剪、数据完整性和更新后的启动确认，不代替实机验收。

### 编译固件（可选）

在已激活的 ESP-IDF 5.5.3 环境中，对新检出的源码执行：

```sh
cd firmware
idf.py set-target esp32c3
idf.py build
```

编译只生成固件，不会生成词书、图库或发布清单，也不会写入设备。

### 开发者使用本地服务（非离线单文件版）

按[操作手册](docs/15-V2本地操作手册.md)准备有权使用的工牌图层和完整 V2 资源目录，再从仓库根目录执行：

```sh
python -B tools/v2/v2stage.py --verify-only
python -B tools/serve.py
```

校验通过后，用桌面 Chrome 或 Edge 打开 <http://127.0.0.1:8766/>。不要直接双击 HTML，也不要把整个工作目录暴露为静态网站。学习机日常使用无需运行该服务。

## 许可与再分发

本项目的原创代码与文档采用 [MIT 许可证](LICENSE)。允许使用、修改、分发和商业使用；分发软件副本或其实质性部分时，须保留版权声明和许可声明。

固件保留 [FoloToy 原始 MIT 声明](firmware/LICENSE)，字体遵循 [SIL OFL 1.1](firmware/assets/fonts/OFL.txt)。第三方组件遵循各自的许可。项目的 MIT 许可不授予商标、校徽、角色插画、配音或教学素材的使用权。

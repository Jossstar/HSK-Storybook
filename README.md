# HSK Storybook

面向留学生的离线汉语学习机。使用电脑选择学习伙伴、搭配 1–4 册词书并制作个人封面。同步完成后，学习者可以断开电脑，在设备上阅读中文例句、查看拼音和英文释义、听配音并复习生词。

**本仓库提供 V2 源码，不是可直接烧录的发行包。** 公开版不含角色图、配音、词书、学校标识、个人照片或设备镜像。没有这些资源也可以构建网页、运行核心测试和校验分区布局。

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

### 使用本地控制台

按[操作手册](docs/15-V2本地操作手册.md)准备有权使用的工牌图层和完整 V2 资源目录，再从仓库根目录执行：

```sh
python -B tools/v2/v2stage.py --verify-only
python -B tools/serve.py
```

校验通过后，用桌面 Chrome 或 Edge 打开 <http://127.0.0.1:8766/>。不要直接双击 HTML，也不要把整个工作目录暴露为静态网站。学习机日常使用无需运行该服务。

## 许可与再分发

本项目的原创代码与文档采用 [MIT 许可证](LICENSE)。允许使用、修改、分发和商业使用；分发软件副本或其实质性部分时，须保留版权声明和许可声明。

固件保留 [FoloToy 原始 MIT 声明](firmware/LICENSE)，字体遵循 [SIL OFL 1.1](firmware/assets/fonts/OFL.txt)。第三方组件遵循各自的许可。项目的 MIT 许可不授予商标、校徽、角色插画、配音或教学素材的使用权。

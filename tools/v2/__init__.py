"""HSK Storybook V2 Python 资源工具链。

模块：
  v2fmt      格式编解码与严格校验（HSD2 / BKC2 / BKP2 / RGA2 / PRF2 / 文本块 / 音频块）
  v2convert  从 VPK1 无损拆分并生成图库包与书册包
  v2plan     安装规划器（块级写入计划与容量账单）
  v2stage    在 staging/v2 生成发布物与清单
  v2sim      容量模拟

所有地址与预算一律通过 tools/layout_v2.py 获取，禁止硬编码。
"""

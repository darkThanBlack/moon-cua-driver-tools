APP_NAME = "微信"
BUNDLE_ID = "com.tencent.xinWeChat"

# 当前基线：微信 4.x 主窗口与搜索弹层的几何（窗口本地像素）
EXPECTED_MAIN_SIZE = (1140.0, 855.0)   # 参考基线；实际按当前窗口动态计算，只校验最小尺寸
MIN_MAIN_SIZE = (760.0, 560.0)
SEARCH_BOX_POINT = (150, 26)          # 主窗口截图坐标（窗口本地）
INPUT_BOX_POINT = (520, 760)          # 消息输入框（窗口本地）
SEND_BUTTON_POINT = (1090, 825)       # 右下角「发送」按钮（窗口本地）
POPUP_WIDTH = 368.0
POPUP_ANCHOR_OFFSET = (48.0, 35.0)    # 相对主窗口 bounds 的偏移（仅作校验/参考）
TITLE_CROP = (300, 0, 500, 60)        # 主窗口顶部标题区域 (x,y,w,h)，用于快速标题校验
SIDEBAR_CROP = (64, 24, 240, 800)     # 左侧会话列表区域 (x,y,w,h)，用于可见列表快速寻人

# 时序
POPUP_APPEAR_TIMEOUT_S = 0.8
POPUP_POLL_INTERVAL_S = 0.08
POPUP_RENDER_WAIT_S = 0.3
POPUP_OCR_RETRY_WAIT_S = 0.2

# 搜索结果的 section 白名单（只处理单聊和群聊）
SECTION_WHITELIST = ("最常使用", "联系人", "群聊", "功能")
OTHER_HEADERS = ("公众号", "服务号", "订阅号", "小程序", "视频号", "文章", "聊天记录", "功能", "网络搜索", "搜索网络结果")
# 第一行所在区域（相对 section header 的 y 范围）
ROW_FIRST_MIN_DY = 8
ROW_FIRST_MAX_DY = 72


def title_crop(width, height):
    return (300, 0, max(120.0, min(500.0, float(width) - 300.0)), 60)


def sidebar_crop(width, height):
    return (64, 24, 240, max(120.0, min(800.0, float(height) - 60.0)))


def input_box_point(width, height):
    return (round(float(width) * 0.45), round(float(height) - 90))


def send_button_point(width, height):
    return (round(float(width) - 50.0), round(float(height) - 30.0))

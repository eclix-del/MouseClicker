#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Windows 鼠标连点器 (Python + tkinter + pynput)

功能:
  - 自定义点击间隔(毫秒) 与 随机抖动
  - 左键 / 右键
  - 单击 / 双击
  - 跟随鼠标 / 固定坐标(可一键拾取)
  - 两种触发模式:
        * 热键启停  (自定义组合键, 抓取方式设置)
        * 鼠标长按转换连点 (按住指定按键即开始连点, 松开停止)
依赖: pynput      (pip install pynput)
打包: pyinstaller --onefile --noconsole mouse_clicker.py
"""
import threading
import time
import random
import tkinter as tk
from tkinter import ttk, messagebox

from pynput import mouse, keyboard
from pynput.mouse import Button, Controller


class AutoClicker:
    def __init__(self, root):
        self.root = root
        self.mouse_ctl = Controller()

        # 运行状态
        self.enabled = False
        self.running = False          # 热键模式: 是否正在连点
        self.holding = False          # 长按模式: 当前是否按住
        self.hold_count = 0           # 长按计数(用 +1/-1 抵消自身生成的点击, 避免反馈死循环)
        self.hotkey_triggered = False
        self.pressed = set()

        # 配置(从 GUI 读取)
        self.interval = 0.1           # 秒
        self.jitter = 0.0             # 秒
        self.button = Button.left
        self.click_count = 1          # 1=单击 2=双击
        self.pos_mode = 'follow'      # follow / fixed
        self.fixed_x = 0
        self.fixed_y = 0
        self.mode = 'hotkey'          # hotkey / longpress
        self.hotkey_set = frozenset({'f6'})
        self.lp_button = Button.left  # 长按模式触发的按键

        # 热键抓取
        self.capturing = False
        self.cap_keys = set()
        self.cap_held = set()

        # 拾取坐标
        self.picking = False

        # 是否正在输入框中打字(打字时不触发热键, 避免编辑设置时误触)
        self.typing = False

        # 监听器 / 线程
        self.kb_listener = None
        self.mouse_listener = None
        self.click_thread = None

        # 回调函数(GUI 更新)
        self.on_status = None
        self._refresh_pos_entries = None

    # ---------- 工具 ----------
    @staticmethod
    def key_name(key):
        try:
            if isinstance(key, keyboard.Key):
                n = key.name.lower()
                if n in ('ctrl_l', 'ctrl_r'):
                    return 'ctrl'
                if n in ('alt_l', 'alt_r'):
                    return 'alt'
                if n in ('shift_l', 'shift_r'):
                    return 'shift'
                if n in ('cmd_l', 'cmd_r'):
                    return 'cmd'
                return n
            if isinstance(key, keyboard.KeyCode) and key.char:
                return key.char.lower()
        except Exception:
            pass
        return None

    def active(self):
        if not self.enabled:
            return False
        if self.mode == 'longpress':
            return self.holding
        return self.running

    # ---------- 点击逻辑 ----------
    def do_click(self):
        try:
            if self.pos_mode == 'fixed':
                self.mouse_ctl.position = (int(self.fixed_x), int(self.fixed_y))
            for _ in range(self.click_count):
                self.mouse_ctl.press(self.button)
                self.mouse_ctl.release(self.button)
        except Exception:
            pass

    def click_loop(self):
        while True:
            if self.active():
                self.do_click()
                iv = max(0.001, self.interval + random.uniform(-self.jitter, self.jitter))
                time.sleep(iv)
            else:
                time.sleep(0.01)

    def ensure_click_thread(self):
        if self.click_thread is None or not self.click_thread.is_alive():
            self.click_thread = threading.Thread(target=self.click_loop, daemon=True)
            self.click_thread.start()

    # ---------- 键盘 ----------
    def on_press(self, key):
        name = self.key_name(key)
        if not name:
            return
        if self.capturing:
            self.cap_held.add(name)
            self.cap_keys.add(name)
            if self.on_status:
                self.on_status("抓取中: " + "+".join(sorted(self.cap_keys)))
            return
        self.pressed.add(name)
        if (self.enabled and not self.typing and self.mode == 'hotkey'
                and self.hotkey_set and self.hotkey_set.issubset(self.pressed)):
            if not self.hotkey_triggered:
                self.hotkey_triggered = True
                self.running = not self.running

    def on_release(self, key):
        name = self.key_name(key)
        if not name:
            return
        if self.capturing:
            self.cap_held.discard(name)
            if not self.cap_held:
                self.finalize_capture()
            return
        self.pressed.discard(name)
        if self.hotkey_triggered and not self.hotkey_set.issubset(self.pressed):
            self.hotkey_triggered = False

    # ---------- 鼠标 ----------
    def on_click(self, x, y, button, pressed):
        if self.picking:
            return  # 拾取坐标交给独立监听器处理
        if self.mode != 'longpress' or button != self.lp_button:
            return
        if pressed:
            self.hold_count += 1
        else:
            self.hold_count = max(0, self.hold_count - 1)
        self.holding = self.hold_count > 0

    # ---------- 监听器(常驻, 保证"设置热键/拾取坐标"在启用前也能用) ----------
    def start_listeners(self):
        if self.kb_listener is None or not self.kb_listener.is_alive():
            self.kb_listener = keyboard.Listener(on_press=self.on_press, on_release=self.on_release)
            self.kb_listener.start()
        if self.mouse_listener is None or not self.mouse_listener.is_alive():
            self.mouse_listener = mouse.Listener(on_click=self.on_click)
            self.mouse_listener.start()

    # ---------- 启用 / 禁用 ----------
    def enable(self):
        self.start_listeners()
        self.ensure_click_thread()
        # 清掉之前的按键残留, 避免误触发
        self.pressed.clear()
        self.hotkey_triggered = False
        self.holding = False
        self.hold_count = 0
        self.running = False
        self.enabled = True

    def disable(self):
        self.enabled = False
        self.running = False
        self.holding = False
        self.hold_count = 0
        self.capturing = False
        # 监听器保持运行, 这样"设置热键/拾取坐标"在禁用状态下仍可用

    # ---------- 热键抓取 ----------
    def start_capture(self):
        self.capturing = True
        self.cap_keys = set()
        self.cap_held = set()

    def finalize_capture(self):
        self.capturing = False
        if self.cap_keys:
            self.hotkey_set = frozenset(self.cap_keys)
        if self.on_status:
            keys = sorted(self.hotkey_set)
            self.on_status("热键: " + "+".join(keys))

    def pick_position(self):
        self.picking = True

        def handler(x, y, button, pressed):
            if pressed:
                self.picking = False
                self.fixed_x, self.fixed_y = x, y
                if self._refresh_pos_entries:
                    self.root.after(0, self._refresh_pos_entries)
                if self.on_status:
                    self.on_status("已拾取坐标: (%d, %d)" % (int(x), int(y)))
                return False  # 停止该临时监听器
            return True

        listener = mouse.Listener(on_click=handler)
        listener.start()


# ================= GUI =================
class App:
    def __init__(self, root):
        self.root = root
        self.root.title("鼠标连点器")
        self.root.geometry("430x630")
        self.root.resizable(False, False)

        self.clicker = AutoClicker(root)
        self.clicker.on_status = self.update_status
        self.clicker._refresh_pos_entries = self.refresh_pos_entries

        self._msg_until = 0  # 临时提示锁定(避免状态轮询覆盖)
        self._build_style()
        self._build_ui()

        # 监听器常驻: 保证"设置热键/拾取坐标"在启用前也能用
        self.clicker.start_listeners()

        # 焦点跟踪: 在输入框打字时不触发热键, 避免编辑设置时误触
        self.root.bind('<FocusIn>', self._on_focus_in)
        self.root.bind('<FocusOut>', lambda e: (setattr(self.clicker, 'typing', False), self.clicker.pressed.clear()))

        self._refresh_status_loop()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_style(self):
        # 配色
        DARK = '#17171f'        # 窗口 / 框架背景
        FIELD = '#262633'       # 输入框 / 普通按钮背景
        HOVER = '#34344a'       # 悬浮背景(深色调, 不会变白)
        PRESS = '#3d3d56'       # 按下背景
        BORDER = '#33334a'      # 边框
        FG = '#e8e8f2'          # 主文字
        MUTED = '#9393a8'       # 次要文字
        ACCENT = '#4f8cff'      # 主题色
        ACCENT_HOVER = '#6aa0ff'
        ACCENT_PRESS = '#3b73e0'

        style = ttk.Style()
        try:
            style.theme_use('clam')
        except Exception:
            pass

        style.configure('.', background=DARK, foreground=FG, font=('Segoe UI', 10))
        style.configure('TFrame', background=DARK)
        style.configure('TLabel', background=DARK, foreground=FG)
        style.configure('Muted.TLabel', background=DARK, foreground=MUTED, font=('Segoe UI', 9))
        style.configure('Title.TLabel', background=DARK, foreground=FG, font=('Segoe UI', 18, 'bold'))
        style.configure('Subtitle.TLabel', background=DARK, foreground=MUTED, font=('Segoe UI', 9))

        style.configure('TLabelFrame', background=DARK, foreground=FG,
                         borderwidth=1, relief='groove', bordercolor=BORDER, labelmargins=(10, 4))
        style.configure('TLabelFrame.Label', background=DARK, foreground=ACCENT,
                        font=('Segoe UI', 10, 'bold'))

        style.configure('TRadiobutton', background=DARK, foreground=FG,
                        indicatorcolor=BORDER, font=('Segoe UI', 10))
        style.configure('TEntry', fieldbackground=FIELD, foreground=FG,
                        bordercolor=BORDER, insertcolor=FG, relief='solid')
        style.configure('TSpinbox', fieldbackground=FIELD, foreground=FG,
                        bordercolor=BORDER, arrowcolor=FG, relief='solid')

        style.configure('TButton', background=FIELD, foreground=FG,
                        bordercolor=BORDER, borderwidth=1, relief='flat', font=('Segoe UI', 10))
        style.configure('Secondary.TButton', background=DARK, foreground=FG,
                        bordercolor=BORDER, borderwidth=1, relief='flat', font=('Segoe UI', 10))
        style.configure('Accent.TButton', background=ACCENT, foreground='#ffffff',
                        borderwidth=0, relief='flat', font=('Segoe UI', 11, 'bold'))

        # 关键: 为各状态显式定义 foreground/background, 悬浮时背景用深色调而非系统默认白
        style.map('TButton',
                  background=[('active', HOVER), ('pressed', PRESS), ('disabled', FIELD)],
                  foreground=[('active', FG), ('pressed', FG), ('disabled', MUTED)],
                  bordercolor=[('active', ACCENT)])
        style.map('Secondary.TButton',
                  background=[('active', HOVER), ('pressed', PRESS), ('disabled', DARK)],
                  foreground=[('active', FG), ('pressed', FG), ('disabled', MUTED)],
                  bordercolor=[('active', ACCENT)])
        style.map('Accent.TButton',
                  background=[('active', ACCENT_HOVER), ('pressed', ACCENT_PRESS), ('disabled', '#33445f')],
                  foreground=[('active', '#ffffff'), ('pressed', '#eaf1ff')])
        style.map('TRadiobutton',
                  background=[('active', DARK)],
                  foreground=[('active', FG)],
                  indicatorcolor=[('selected', ACCENT), ('pressed', ACCENT), ('!selected', BORDER)])
        style.map('TEntry',
                  fieldbackground=[('focus', '#2f2f45'), ('disabled', DARK)],
                  foreground=[('disabled', MUTED)],
                  bordercolor=[('focus', ACCENT)])
        style.map('TSpinbox',
                  fieldbackground=[('focus', '#2f2f45'), ('disabled', DARK)],
                  foreground=[('disabled', MUTED)],
                  bordercolor=[('focus', ACCENT)],
                  arrowcolor=[('pressed', ACCENT)])

        self.root.configure(bg=DARK)
        self._colors = dict(DARK=DARK, FG=FG, MUTED=MUTED, ACCENT=ACCENT,
                            ACCENT_HOVER=ACCENT_HOVER, FIELD=FIELD, HOVER=HOVER)

    def _build_ui(self):
        pad = {'padx': 14, 'pady': 6}

        # ---- 顶部标题 ----
        header = ttk.Frame(self.root)
        header.pack(fill='x', padx=16, pady=(14, 4))
        ttk.Label(header, text="鼠标连点器", style='Title.TLabel').pack(side='left')
        ttk.Label(header, text="自动点击 · 热键 / 长按", style='Subtitle.TLabel').pack(side='left', padx=(10, 0), pady=(7, 0))

        # ---- 点击设置 ----
        f1 = ttk.LabelFrame(self.root, text="点击设置", padding=8)
        f1.pack(fill='x', **pad)
        ttk.Label(f1, text="间隔(毫秒):").grid(row=0, column=0, sticky='w')
        self.interval_var = tk.StringVar(value="100")
        ttk.Spinbox(f1, from_=1, to=60000, textvariable=self.interval_var, width=9).grid(row=0, column=1)
        ttk.Label(f1, text="随机抖动(±毫秒):").grid(row=0, column=2, sticky='w', padx=(8, 0))
        self.jitter_var = tk.StringVar(value="0")
        ttk.Spinbox(f1, from_=0, to=5000, textvariable=self.jitter_var, width=9).grid(row=0, column=3)

        ttk.Label(f1, text="按键:").grid(row=1, column=0, sticky='w', pady=(8, 0))
        self.btn_var = tk.StringVar(value="left")
        ttk.Radiobutton(f1, text="左键", variable=self.btn_var, value="left").grid(row=1, column=1, sticky='w', pady=(8, 0))
        ttk.Radiobutton(f1, text="右键", variable=self.btn_var, value="right").grid(row=1, column=2, sticky='w', pady=(8, 0))
        ttk.Label(f1, text="类型:").grid(row=2, column=0, sticky='w', pady=(6, 0))
        self.type_var = tk.StringVar(value="single")
        ttk.Radiobutton(f1, text="单击", variable=self.type_var, value="single").grid(row=2, column=1, sticky='w', pady=(6, 0))
        ttk.Radiobutton(f1, text="双击", variable=self.type_var, value="double").grid(row=2, column=2, sticky='w', pady=(6, 0))

        # ---- 点击位置 ----
        f2 = ttk.LabelFrame(self.root, text="点击位置", padding=8)
        f2.pack(fill='x', **pad)
        self.pos_var = tk.StringVar(value="follow")
        ttk.Radiobutton(f2, text="跟随鼠标", variable=self.pos_var, value="follow", command=self.on_pos_change).grid(row=0, column=0, sticky='w')
        ttk.Radiobutton(f2, text="固定坐标", variable=self.pos_var, value="fixed", command=self.on_pos_change).grid(row=0, column=1, sticky='w')
        ttk.Label(f2, text="X:").grid(row=1, column=0, sticky='w', pady=(6, 0))
        self.x_var = tk.StringVar(value="0")
        self.x_entry = ttk.Entry(f2, textvariable=self.x_var, width=8, state='disabled')
        self.x_entry.grid(row=1, column=1, sticky='w', pady=(6, 0))
        ttk.Label(f2, text="Y:").grid(row=1, column=2, sticky='w', pady=(6, 0))
        self.y_var = tk.StringVar(value="0")
        self.y_entry = ttk.Entry(f2, textvariable=self.y_var, width=8, state='disabled')
        self.y_entry.grid(row=1, column=3, sticky='w', pady=(6, 0))
        self.pick_btn = ttk.Button(f2, text="拾取坐标", command=self.on_pick, state='disabled', style='Secondary.TButton')
        self.pick_btn.grid(row=2, column=0, columnspan=4, sticky='w', pady=(6, 0))
        ttk.Label(f2, text="固定坐标模式: 启用后点“拾取坐标”, 再在屏幕上点一下即可。",
                  font=('Segoe UI', 8)).grid(row=3, column=0, columnspan=4, sticky='w')

        # ---- 触发模式 ----
        f3 = ttk.LabelFrame(self.root, text="触发模式", padding=8)
        f3.pack(fill='x', **pad)
        self.mode_var = tk.StringVar(value="hotkey")
        ttk.Radiobutton(f3, text="热键启停", variable=self.mode_var, value="hotkey", command=self.on_mode_change).grid(row=0, column=0, sticky='w')
        ttk.Radiobutton(f3, text="鼠标长按连点", variable=self.mode_var, value="longpress", command=self.on_mode_change).grid(row=0, column=1, sticky='w')

        # 热键区
        self.hk_frame = ttk.Frame(f3)
        self.hk_frame.grid(row=1, column=0, columnspan=2, sticky='w', pady=(6, 0))
        ttk.Label(self.hk_frame, text="热键:").grid(row=0, column=0, sticky='w')
        self.hk_var = tk.StringVar(value="f6")
        self.hk_label = ttk.Label(self.hk_frame, textvariable=self.hk_var, width=14, anchor='center',
                                  background='#262633', foreground='#4f8cff',
                                  font=('Segoe UI', 10, 'bold'), relief='solid', borderwidth=1)
        self.hk_label.grid(row=0, column=1, padx=4)
        self.set_hk_btn = ttk.Button(self.hk_frame, text="设置热键", command=self.on_set_hotkey, width=10, style='Secondary.TButton')
        self.set_hk_btn.grid(row=0, column=2)

        # 长按区
        self.lp_frame = ttk.Frame(f3)
        self.lp_frame.grid(row=2, column=0, columnspan=2, sticky='w', pady=(6, 0))
        ttk.Label(self.lp_frame, text="长按按键:").grid(row=0, column=0, sticky='w')
        self.lpbtn_var = tk.StringVar(value="left")
        ttk.Radiobutton(self.lp_frame, text="左键", variable=self.lpbtn_var, value="left").grid(row=0, column=1, sticky='w')
        ttk.Radiobutton(self.lp_frame, text="右键", variable=self.lpbtn_var, value="right").grid(row=0, column=2, sticky='w')
        ttk.Radiobutton(self.lp_frame, text="中键", variable=self.lpbtn_var, value="middle").grid(row=0, column=3, sticky='w')
        self.lp_frame.grid_remove()  # 默认隐藏(热键模式)

        # ---- 状态 + 控制 ----
        f4 = ttk.Frame(self.root, padding=(12, 5))
        f4.pack(fill='x')
        self.status_var = tk.StringVar(value="未启用")
        self.status_label = ttk.Label(f4, textvariable=self.status_var, font=('Segoe UI', 13, 'bold'),
                                      foreground='#e8e8f2')
        self.status_label.pack(anchor='center', pady=(0, 10))
        self.toggle_btn = ttk.Button(f4, text="启 用", command=self.on_toggle, width=20, style='Accent.TButton')
        self.toggle_btn.pack(anchor='center')
        ttk.Label(f4, text="启用后: 热键模式按设定热键开始/停止; 长按模式按住对应按键即可连点。",
                  wraplength=390, justify='center', font=('Segoe UI', 8)).pack(anchor='center', pady=(10, 0))

    def on_pos_change(self):
        fixed = self.pos_var.get() == 'fixed'
        st = 'normal' if fixed else 'disabled'
        self.x_entry.configure(state=st)
        self.y_entry.configure(state=st)
        self.pick_btn.configure(state=st)

    def on_mode_change(self):
        if self.mode_var.get() == 'hotkey':
            self.lp_frame.grid_remove()
            self.hk_frame.grid()
        else:
            self.hk_frame.grid_remove()
            self.lp_frame.grid()

    def on_pick(self):
        self.clicker.pick_position()
        self.update_status("请在屏幕上点击一次以拾取坐标…")

    def refresh_pos_entries(self):
        self.x_var.set(str(int(self.clicker.fixed_x)))
        self.y_var.set(str(int(self.clicker.fixed_y)))

    def on_set_hotkey(self):
        self.clicker.start_capture()
        self.update_status("请在键盘上按下要设置的快捷键…(按完自动确认)")
        self.set_hk_btn.configure(text="按下中…")

        def wait():
            if self.clicker.capturing:
                self.root.after(100, wait)
            else:
                keys = sorted(self.clicker.hotkey_set)
                self.hk_var.set("+".join(keys))
                self.set_hk_btn.configure(text="设置热键")

        self.root.after(100, wait)

    def on_toggle(self):
        if not self.clicker.enabled:
            if not self.read_config():
                return
            self.clicker.enable()
            self.toggle_btn.configure(text="禁 用")
            self.update_status("已启用 · 待触发")
        else:
            self.clicker.disable()
            self.toggle_btn.configure(text="启 用")
            self.update_status("未启用")

    def read_config(self):
        try:
            self.clicker.interval = max(0.001, float(self.interval_var.get()) / 1000.0)
            self.clicker.jitter = max(0.0, float(self.jitter_var.get()) / 1000.0)
        except ValueError:
            messagebox.showerror("错误", "间隔/抖动必须是数字(毫秒)")
            return False
        self.clicker.button = Button.left if self.btn_var.get() == 'left' else Button.right
        self.clicker.click_count = 2 if self.type_var.get() == 'double' else 1
        self.clicker.pos_mode = self.pos_var.get()
        if self.clicker.pos_mode == 'fixed':
            try:
                self.clicker.fixed_x = int(self.x_var.get())
                self.clicker.fixed_y = int(self.y_var.get())
            except ValueError:
                messagebox.showerror("错误", "坐标必须是整数")
                return False
        self.clicker.mode = self.mode_var.get()
        lp = self.lpbtn_var.get()
        self.clicker.lp_button = {'left': Button.left, 'right': Button.right, 'middle': Button.middle}[lp]
        return True

    def update_status(self, text):
        self.status_var.set(text)
        self._msg_until = time.time() + 2.5  # 临时提示, 2.5 秒内不被轮询覆盖

    def _refresh_status_loop(self):
        c = self.clicker
        col = self._colors
        if time.time() < self._msg_until:
            self.root.after(200, self._refresh_status_loop)
            return
        if c.enabled and c.active():
            self.status_var.set("● 连点中…")
            self.status_label.configure(foreground=col['ACCENT_HOVER'])
        elif c.enabled:
            if c.mode == 'longpress':
                self.status_var.set("已启用 · 按住 %s 键连点" % self.lpbtn_var.get())
            else:
                self.status_var.set("已启用 · 按 %s 开始/停止" % self.hk_var.get())
            self.status_label.configure(foreground=col['FG'])
        else:
            self.status_var.set("未启用")
            self.status_label.configure(foreground=col['MUTED'])
        self.root.after(200, self._refresh_status_loop)

    def on_close(self):
        self.clicker.disable()
        # 停止常驻监听器, 否则进程无法退出
        if self.clicker.kb_listener:
            try:
                self.clicker.kb_listener.stop()
            except Exception:
                pass
        if self.clicker.mouse_listener:
            try:
                self.clicker.mouse_listener.stop()
            except Exception:
                pass
        self.root.destroy()

    def _on_focus_in(self, event):
        w = self.root.focus_get()
        self.clicker.typing = isinstance(w, (ttk.Entry, ttk.Spinbox))


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()

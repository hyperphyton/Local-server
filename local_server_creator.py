#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Локальный сервер — окно создания и управления (Tkinter).

Возможности окна:
  * выбор порта, хоста, корневой папки сайта;
  * выбор HTML-страницы из готовых шаблонов или собственный код;
  * запуск/остановка HTTP-сервера прямо из окна;
  * лог запросов в реальном времени;
  * копирование адресов localhost / LAN, открытие браузера.

Запуск:  python3 local_server_creator.py
Требуется только стандартная библиотека Python (tkinter).
"""

import os
import sys
import json
import socket
import threading
import webbrowser
from datetime import datetime
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

try:
    import tkinter as tk
    from tkinter import ttk, scrolledtext, filedialog, messagebox
except ImportError:
    print("Не найден модуль tkinter. Установите его, например:\n"
          "  Debian/Ubuntu: sudo apt install python3-tk\n"
          "  Windows/macOS: обычно идёт в комплекте с Python.")
    sys.exit(1)

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "server_settings.json")

DEFAULT_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  body {{ font-family: Arial, sans-serif; text-align: center; padding-top: 60px;
         background: linear-gradient(135deg,#1e3c72,#2a5298); color:#fff; }}
  h1 {{ font-size: 42px; margin-bottom: 10px; }}
  p  {{ font-size: 18px; opacity: .85; }}
</style>
</head>
<body>
  <h1>🚀 {title}</h1>
  <p>Это страница работает на вашем локальном сервере.</p>
</body>
</html>
"""

BLANK_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<title>Моя страница</title>
</head>
<body>
<h1>Привет, мир!</h1>
</body>
</html>
"""

TEMPLATES = {
    "Пустая страница": BLANK_HTML,
    "Страница «Запуск выполнен»": DEFAULT_HTML,
    "Лендинг с карточками": """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; background:#f4f6fb; color:#222; }}
  header {{ background:#222; color:#fff; padding:24px; text-align:center; }}
  .cards {{ display:flex; gap:16px; justify-content:center; flex-wrap:wrap; padding:32px; }}
  .card {{ background:#fff; border-radius:12px; box-shadow:0 4px 14px rgba(0,0,0,.08);
           padding:24px; width:260px; }}
  .card h3 {{ margin-bottom:8px; }}
  footer {{ text-align:center; padding:16px; color:#888; }}
</style>
</head>
<body>
<header><h1>{title}</h1></header>
<div class="cards">
  <div class="card"><h3>⚡ Быстро</h3><p>Сервер запускается за секунду прямо из окна.</p></div>
  <div class="card"><h3>🔒 Локально</h3><p>Данные не покидают ваш компьютер.</p></div>
  <div class="card"><h3>🌐 По сети</h3><p>Открывайте страницу с любого устройства в LAN.</p></div>
</div>
<footer>Собственный HTML из окна «Локальный сервер»</footer>
</body>
</html>
""",
}


def get_lan_ip():
    """Best-effort определение локального IP машины."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except Exception:
            ip = "127.0.0.1"
    finally:
        s.close()
    return ip


class QuietHandler(SimpleHTTPRequestHandler):
    """Handler: логи запросов идут в callback окна; корень и настройки — класс-атрибуты."""

    log_callback = None      # функция app._log
    show_requests = True     # писать ли HTTP-запросы в журнал
    site_root = ""           # папка сайта
    no_cache = False         # добавлять заголовки против кэширования
    index_pages = ("index.html", "index.htm")

    def translate_path(self, path):
        # собственный вариант: всегда отдаём файлы из выбранной папки сайта
        import urllib.parse, posixpath
        path = path.split("?", 1)[0]
        path = path.split("#", 1)[0]
        trailing_slash = path.rstrip().endswith("/")
        try:
            path = urllib.parse.unquote(path, errors="surrogatepass")
        except UnicodeDecodeError:
            path = urllib.parse.unquote(path)
        path = posixpath.normpath(path)
        words = [w for w in path.split("/") if w]
        full = self.site_root or os.getcwd()
        for word in words:
            if os.path.dirname(word) or word in (os.curdir, os.pardir):
                continue
            full = os.path.join(full, word)
        if trailing_slash:
            full += "/"
        return full

    def log_message(self, fmt, *args):
        if self.log_callback and self.show_requests:
            self.log_callback("%s - %s" % (self.address_string(), fmt % args))

    def end_headers(self):
        if self.no_cache:
            self.send_header("Cache-Control",
                             "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
        super().end_headers()


class LocalServerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Создание локального сервера")
        self.geometry("980x680")
        self.minsize(860, 600)

        self.httpd = None
        self.server_thread = None
        self.handler_cls = type("BoundQuietHandler", (QuietHandler,), {})

        self._build_vars()
        self._build_ui()
        self._load_config()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------------- переменные ----------------
    def _build_vars(self):
        self.var_port = tk.StringVar(value="8000")
        self.var_host = tk.StringVar(value=get_lan_ip())
        self.var_root = tk.StringVar(value=os.getcwd())
        self.var_title = tk.StringVar(value="Мой локальный сайт")
        self.var_template = tk.StringVar(value=list(TEMPLATES.keys())[1])
        self.var_open_browser = tk.BooleanVar(value=True)
        self.var_show_requests = tk.BooleanVar(value=True)
        self.var_cache = tk.BooleanVar(value=False)
        self.var_index_name = tk.StringVar(value="index.html")
        self.status_var = tk.StringVar(value="Сервер остановлен")

    # ---------------- интерфейс ----------------
    def _build_ui(self):
        style = ttk.Style(self)
        if "clam" in style.theme_names():
            style.theme_use("clam")

        main = ttk.Frame(self, padding=10)
        main.pack(fill="both", expand=True)

        notebook = ttk.Notebook(main)
        notebook.pack(fill="both", expand=True)

        tab_settings = ttk.Frame(notebook, padding=10)
        tab_html = ttk.Frame(notebook, padding=10)
        tab_log = ttk.Frame(notebook, padding=10)
        notebook.add(tab_settings, text="  Настройки  ")
        notebook.add(tab_html, text="  HTML страницы  ")
        notebook.add(tab_log, text="  Журнал  ")

        # ===== Вкладка настроек =====
        net = ttk.LabelFrame(tab_settings, text=" Сеть ", padding=10)
        net.pack(fill="x", pady=(0, 10))

        ttk.Label(net, text="Порт:").grid(row=0, column=0, sticky="w")
        sp = ttk.Spinbox(net, from_=1, to=65535, width=10,
                         textvariable=self.var_port)
        sp.grid(row=0, column=1, sticky="w", padx=(6, 20))
        ttk.Button(net, text="Проверить порт", width=14,
                   command=self._check_port).grid(row=0, column=2, sticky="w")

        ttk.Label(net, text="Хост (IP):").grid(row=1, column=0, sticky="w",
                                               pady=(8, 0))
        host_combo = ttk.Combobox(net, width=20, textvariable=self.var_host,
                                  values=["127.0.0.1", get_lan_ip(), "0.0.0.0"])
        host_combo.grid(row=1, column=1, sticky="w", padx=(6, 20), pady=(8, 0))
        ttk.Label(net, foreground="#666",
                  text="0.0.0.0 — доступ со всех устройств сети").grid(
            row=1, column=2, sticky="w", pady=(8, 0))

        path = ttk.LabelFrame(tab_settings, text=" Папка сайта ", padding=10)
        path.pack(fill="x", pady=(0, 10))
        ttk.Entry(path, textvariable=self.var_root).pack(
            side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Button(path, text="Обзор…", command=self._choose_folder).pack(
            side="left", padx=(0, 6))
        ttk.Button(path, text="Создать папку проекта",
                   command=self._create_project_folder).pack(side="left")

        opt = ttk.LabelFrame(tab_settings, text=" Дополнительно ", padding=10)
        opt.pack(fill="x", pady=(0, 10))
        ttk.Checkbutton(opt, text="Открыть браузер после запуска",
                        variable=self.var_open_browser).grid(
            row=0, column=0, sticky="w")
        ttk.Checkbutton(opt, text="Показывать HTTP-запросы в журнале",
                        variable=self.var_show_requests).grid(
            row=1, column=0, sticky="w")
        ttk.Checkbutton(opt, text="Разрешить кэширование браузером",
                        variable=self.var_cache).grid(
            row=2, column=0, sticky="w")
        ttk.Label(opt, text="Имя главного файла:").grid(
            row=3, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(opt, textvariable=self.var_index_name, width=18).grid(
            row=3, column=1, sticky="w", padx=6, pady=(6, 0))

        # ===== Вкладка HTML =====
        top = ttk.Frame(tab_html)
        top.pack(fill="x", pady=(0, 6))
        ttk.Label(top, text="Шаблон:").pack(side="left")
        combo = ttk.Combobox(top, textvariable=self.var_template,
                             values=list(TEMPLATES.keys()),
                             state="readonly", width=30)
        combo.pack(side="left", padx=6)
        combo.bind("<<ComboboxSelected>>", lambda e: self._apply_template())
        ttk.Button(top, text="Применить шаблон",
                   command=self._apply_template).pack(side="left", padx=4)
        ttk.Button(top, text="Сохранить index.html в папку сайта",
                   command=self._save_html_to_root).pack(side="right")

        ttk.Label(tab_html, text="Заголовок <title> для шаблонов:").pack(
            anchor="w")
        ttk.Entry(tab_html, textvariable=self.var_title, width=40).pack(
            anchor="w", pady=(2, 6))

        ttk.Label(tab_html,
                  text="HTML-код страницы (можно редактировать вручную):").pack(
            anchor="w")
        self.html_text = scrolledtext.ScrolledText(tab_html, wrap="none",
                                                   font=("Consolas", 11))
        self.html_text.pack(fill="both", expand=True)
        self._apply_template()

        # ===== Вкладка журнала =====
        ctrl = ttk.Frame(tab_log)
        ctrl.pack(fill="x", pady=(0, 6))
        ttk.Button(ctrl, text="Очистить журнал",
                   command=lambda: self._set_log("", replace=True)).pack(
            side="left", padx=(0, 6))
        ttk.Button(ctrl, text="Копировать адрес localhost",
                   command=self._copy_local).pack(side="left", padx=4)
        ttk.Button(ctrl, text="Копировать адрес по сети (LAN)",
                   command=self._copy_lan).pack(side="left", padx=4)
        ttk.Button(ctrl, text="Открыть в браузере",
                   command=self._open_browser).pack(side="left", padx=4)

        self.log_text = scrolledtext.ScrolledText(
            tab_log, state="disabled", font=("Consolas", 10),
            background="#1e1e1e", foreground="#d4d4d4")
        self.log_text.pack(fill="both", expand=True)

        # ===== Нижняя панель управления =====
        bottom = ttk.Frame(main, padding=(0, 8, 0, 0))
        bottom.pack(fill="x")
        self.btn_start = ttk.Button(bottom, text="▶ Запустить сервер",
                                    command=self.start_server)
        self.btn_start.pack(side="left")
        self.btn_stop = ttk.Button(bottom, text="■ Остановить",
                                   command=self.stop_server, state="disabled")
        self.btn_stop.pack(side="left", padx=6)
        ttk.Button(bottom, text="Сохранить настройки",
                   command=self._save_config).pack(side="left", padx=6)
        ttk.Label(bottom, textvariable=self.status_var,
                  foreground="#0066aa").pack(side="right")

    # ---------------- вспомогательное ----------------
    def _apply_template(self):
        tpl = TEMPLATES.get(self.var_template.get(), BLANK_HTML)
        code = tpl.format(title=self.var_title.get() or "Мой сайт")
        self.html_text.delete("1.0", "end")
        self.html_text.insert("1.0", code)

    def _log(self, msg):
        stamp = datetime.now().strftime("%H:%M:%S")

        def append():
            self.log_text.configure(state="normal")
            self.log_text.insert("end", f"[{stamp}] {msg}\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.after(0, append)

    def _set_log(self, text, replace=False):
        self.log_text.configure(state="normal")
        if replace:
            self.log_text.delete("1.0", "end")
        else:
            self.log_text.insert("end", text)
        self.log_text.configure(state="disabled")

    def _current_url(self):
        host = self.var_host.get().strip() or "127.0.0.1"
        if host == "0.0.0.0":
            host = "localhost"
        return f"http://{host}:{self.var_port.get()}/"

    # ---------------- действия UI ----------------
    def _choose_folder(self):
        folder = filedialog.askdirectory(initialdir=self.var_root.get(),
                                         title="Выберите папку сайта")
        if folder:
            self.var_root.set(folder)

    def _create_project_folder(self):
        base = filedialog.askdirectory(title="Где создать папку проекта?")
        if not base:
            return
        name = self.var_title.get().strip().replace(" ", "_") or "my_site"
        folder = os.path.join(base, name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, self.var_index_name.get() or "index.html"),
                  "w", encoding="utf-8") as f:
            f.write(self.html_text.get("1.0", "end-1c"))
        self.var_root.set(folder)
        self._log(f"Создана папка проекта: {folder} (с index.html)")

    def _save_html_to_root(self):
        root = self.var_root.get().strip()
        if not os.path.isdir(root):
            messagebox.showerror("Ошибка", f"Папка не найдена: {root}")
            return
        index_name = self.var_index_name.get().strip() or "index.html"
        target = os.path.join(root, index_name)
        try:
            with open(target, "w", encoding="utf-8") as f:
                f.write(self.html_text.get("1.0", "end-1c"))
            self._log(f"HTML сохранён в {target}")
            messagebox.showinfo("Сохранено", f"Файл сохранён:\n{target}")
        except OSError as e:
            messagebox.showerror("Ошибка записи", str(e))

    def _check_port(self):
        try:
            port = int(self.var_port.get())
        except ValueError:
            messagebox.showerror("Ошибка", "Порт должен быть числом от 1 до 65535")
            return
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1)
        free = s.connect_ex(("127.0.0.1", port)) != 0
        s.close()
        if free:
            messagebox.showinfo("Порт свободен",
                                f"Порт {port} свободен — можно запускать.")
        else:
            messagebox.showwarning("Порт занят",
                                   f"Порт {port} уже используется другим процессом.")

    def _copy_local(self):
        url = f"http://127.0.0.1:{self.var_port.get()}/"
        self.clipboard_clear()
        self.clipboard_append(url)
        self._log(f"Скопирован адрес: {url}")

    def _copy_lan(self):
        url = f"http://{get_lan_ip()}:{self.var_port.get()}/"
        self.clipboard_clear()
        self.clipboard_append(url)
        self._log(f"Скопирован адрес: {url}")

    def _open_browser(self):
        webbrowser.open(self._current_url())

    # ---------------- сервер ----------------
    def start_server(self):
        if self.httpd is not None:
            return
        # валидация
        try:
            port = int(self.var_port.get())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror("Ошибка", "Некорректный порт (нужно 1–65535)")
            return

        root = self.var_root.get().strip()
        if not os.path.isdir(root):
            messagebox.showerror("Ошибка", f"Папка не найдена: {root}")
            return

        index_name = self.var_index_name.get().strip() or "index.html"
        index_path = os.path.join(root, index_name)
        html_code = self.html_text.get("1.0", "end-1c")
        if not os.path.exists(index_path):
            try:
                with open(index_path, "w", encoding="utf-8") as f:
                    f.write(html_code)
                self._log(f"Файл {index_path} создан из редактора HTML.")
            except OSError as e:
                messagebox.showerror("Ошибка записи", str(e))
                return

        host = self.var_host.get().strip() or "0.0.0.0"
        no_cache = not self.var_cache.get()
        handler_cls = self.handler_cls
        handler_cls.site_root = root
        handler_cls.show_requests = self.var_show_requests.get()
        handler_cls.no_cache = no_cache
        handler_cls.log_callback = self._log
        handler_cls.index_pages = (index_name,) + tuple(
            i for i in ("index.html", "index.htm") if i != index_name)

        try:
            self.httpd = ThreadingHTTPServer((host, port), handler_cls)
        except OSError as e:
            messagebox.showerror("Ошибка запуска",
                                 f"Не удалось запустить сервер на "
                                 f"{host}:{port}\n{e}")
            self.httpd = None
            return

        self.server_thread = threading.Thread(target=self.httpd.serve_forever,
                                              daemon=True)
        self.server_thread.start()

        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        url = self._current_url()
        lan_url = f"http://{get_lan_ip()}:{port}/"
        self.status_var.set(f"Сервер работает: {url}")
        self._log(f"Сервер запущен. Корень: {root}")
        self._log(f"Адрес: {url}   (в сети: {lan_url})")
        if self.var_open_browser.get():
            webbrowser.open(url)

    def stop_server(self):
        if self.httpd is None:
            return
        httpd, self.httpd = self.httpd, None
        threading.Thread(target=httpd.shutdown, daemon=True).start()
        self.btn_start.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.status_var.set("Сервер остановлен")
        self._log("Сервер остановлен.")

    # ---------------- конфиг ----------------
    def _save_config(self):
        cfg = {
            "port": self.var_port.get(),
            "host": self.var_host.get(),
            "root": self.var_root.get(),
            "title": self.var_title.get(),
            "template": self.var_template.get(),
            "html": self.html_text.get("1.0", "end-1c"),
            "open_browser": self.var_open_browser.get(),
            "show_requests": self.var_show_requests.get(),
            "cache": self.var_cache.get(),
            "index_name": self.var_index_name.get(),
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            self._log(f"Настройки сохранены в {CONFIG_FILE}")
        except OSError as e:
            messagebox.showerror("Ошибка", f"Не удалось сохранить настройки: {e}")

    def _load_config(self):
        if not os.path.exists(CONFIG_FILE):
            return
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                cfg = json.load(f)
            self.var_port.set(str(cfg.get("port", "8000")))
            self.var_host.set(cfg.get("host", self.var_host.get()))
            self.var_root.set(cfg.get("root", self.var_root.get()))
            self.var_title.set(cfg.get("title", self.var_title.get()))
            self.var_template.set(cfg.get("template", self.var_template.get()))
            self.var_open_browser.set(bool(cfg.get("open_browser", True)))
            self.var_show_requests.set(bool(cfg.get("show_requests", True)))
            self.var_cache.set(bool(cfg.get("cache", False)))
            self.var_index_name.set(cfg.get("index_name", "index.html"))
            if cfg.get("html"):
                self.html_text.delete("1.0", "end")
                self.html_text.insert("1.0", cfg["html"])
            self._log("Загружены сохранённые настройки.")
        except (OSError, json.JSONDecodeError) as e:
            self._log(f"Не удалось прочитать конфиг: {e}")

    def _on_close(self):
        self.stop_server()
        self.destroy()


if __name__ == "__main__":
    app = LocalServerApp()
    app.mainloop()

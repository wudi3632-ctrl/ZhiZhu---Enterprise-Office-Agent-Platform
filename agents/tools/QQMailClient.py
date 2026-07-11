import os
import imaplib
import smtplib
import email

from pathlib import Path

from email.header import decode_header
from email.utils import parseaddr

from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
from email.mime.application import MIMEApplication
from email.header import Header
from bs4 import BeautifulSoup


class QQMailClient:

    def __init__(
        self,
        email_addr: str,
        auth_code: str,
        save_dir: str = "../../attachments"
    ):

        self.email_addr = email_addr
        self.auth_code = auth_code

        self.save_dir = Path(save_dir)
        self.save_dir.mkdir(
            parents=True,
            exist_ok=True
        )

        self.imap = None
        self.smtp = None

    # ==================================================
    # IMAP连接（收邮件）
    # ==================================================
    def connect(self):

        self.imap = imaplib.IMAP4_SSL(
            "imap.qq.com"
        )

        self.imap.login(
            self.email_addr,
            self.auth_code
        )

        print("IMAP连接成功")

    # ==================================================
    # SMTP连接（发邮件）
    # ==================================================
    def connect_smtp(self):

        self.smtp = smtplib.SMTP_SSL(
            "smtp.qq.com",
            465
        )

        self.smtp.login(
            self.email_addr,
            self.auth_code
        )

        print("SMTP连接成功")

    # ==================================================
    # 连接保活/重连（防止 socket 被服务器超时关闭后报 10054）
    # ==================================================
    def _ensure_imap_connected(self):
        """调用任何 IMAP 操作前先调用，确保 socket 还活着"""
        if self.imap is None:
            self.connect()
            return
        try:
            # NOOP 是 IMAP 标准的保活探测命令，不影响任何状态
            typ, _ = self.imap.noop()
            if typ != "OK":
                raise RuntimeError("NOOP 返回非 OK")
        except Exception as e:
            print(f"[WARN] IMAP 连接已失效({e}),正在重连...")
            try:
                self.imap.logout()
            except Exception:
                pass
            self.imap = None
            self.connect()

    def _ensure_smtp_connected(self):
        """发送邮件前调用，确保 SMTP 还活着"""
        if self.smtp is None:
            self.connect_smtp()
            return
        try:
            status, _ = self.smtp.noop()
            if status != 250:
                raise RuntimeError("SMTP NOOP 失败")
        except Exception as e:
            print(f"[WARN] SMTP 连接已失效({e}),正在重连...")
            try:
                self.smtp.quit()
            except Exception:
                pass
            self.smtp = None
            self.connect_smtp()

    # ==================================================
    # 关闭连接
    # ==================================================
    def close(self):

        try:
            if self.imap:
                self.imap.logout()
        except:
            pass

        try:
            if self.smtp:
                self.smtp.quit()
        except:
            pass

    # ==================================================
    # MIME字符串解码
    # ==================================================
    def decode_mime_str(
        self,
        text
    ):

        if not text:
            return ""

        result = ""

        for part, charset in decode_header(text):

            try:

                if isinstance(part, bytes):

                    result += part.decode(
                        charset or "utf-8",
                        errors="ignore"
                    )

                else:

                    result += part

            except:

                try:

                    result += part.decode(
                        "gb18030",
                        errors="ignore"
                    )

                except:
                    pass

        return result

    # ==================================================
    # 邮件正文解码
    # ==================================================
    def decode_email_body(
        self,
        payload,
        charset
    ):

        candidates = []

        if charset:
            candidates.append(charset)

        candidates.extend(
            [
                "utf-8",
                "gb18030",
                "gbk",
                "gb2312"
            ]
        )

        for enc in candidates:

            try:
                return payload.decode(enc)

            except:
                pass

        return payload.decode(
            "utf-8",
            errors="ignore"
        )

    # ==================================================
    # 提取正文
    # ==================================================
    def get_body(self, msg):

        text_body = None
        html_body = None

        # 遍历所有 MIME part
        for part in msg.walk():

            content_type = part.get_content_type()
            disposition = str(part.get("Content-Disposition", ""))

            # 跳过附件
            if "attachment" in disposition.lower():
                continue

            payload = part.get_payload(decode=True)
            if not payload:
                continue

            charset = part.get_content_charset()

            # ====== 1. plain ======
            if content_type == "text/plain":
                try:
                    text_body = self.decode_email_body(payload, charset).strip()
                except:
                    pass

            # ====== 2. html ======
            elif content_type == "text/html":
                try:
                    html = self.decode_email_body(payload, charset)
                    html_body = html.strip()
                except:
                    pass

        # ===== 优先 plain =====
        if text_body:
            return text_body

        # ===== fallback html =====
        if html_body:
            # HTML → 纯文本
            soup = BeautifulSoup(html_body, "html.parser")

            # 去掉脚本/样式
            for tag in soup(["script", "style"]):
                tag.decompose()

            text = soup.get_text(separator="\n")

            # 简单清洗空行
            lines = [l.strip() for l in text.splitlines()]
            return "\n".join([l for l in lines if l])

        return ""

    # ==================================================
    # 保存附件
    # ==================================================
    def save_attachment(
        self,
        part
    ):

        filename = part.get_filename()

        if not filename:
            return None

        filename = self.decode_mime_str(
            filename
        )

        filepath = (
            self.save_dir /
            filename
        )

        with open(
            filepath,
            "wb"
        ) as f:

            f.write(
                part.get_payload(
                    decode=True
                )
            )

        return str(filepath)

    # ==================================================
    # 解析发件人
    # ==================================================
    def parse_sender(
        self,
        from_header
    ):

        name, addr = parseaddr(
            from_header
        )

        return {
            "name":
                self.decode_mime_str(name),
            "email":
                addr
        }

    # ==================================================
    # 获取最近邮件
    # ==================================================
    def fetch_latest(
        self,
        num=5,
        download_attachment=True
    ):

        self._ensure_imap_connected()

        self.imap.select(
            "INBOX"
        )

        status, messages = self.imap.search(
            None,
            "ALL"
        )

        mail_ids = messages[0].split()

        results = []

        for mail_id in mail_ids[-num:]:

            status, msg_data = self.imap.fetch(
                mail_id,
                "(RFC822)"
            )

            raw_email = msg_data[0][1]

            msg = email.message_from_bytes(
                raw_email
            )

            # for part in msg.walk():

            #     print("=" * 50)

            #     print("Content-Type:",
            #         part.get_content_type())

            #     print("Disposition:",
            #         part.get(
            #             "Content-Disposition"
            #         ))

            #     print("Charset:",
            #         part.get_content_charset())

            sender = self.parse_sender(
                msg.get(
                    "From",
                    ""
                )
            )

            mail_info = {

                "uid":
                    mail_id.decode(),

                "subject":
                    self.decode_mime_str(
                        msg.get(
                            "Subject",
                            ""
                        )
                    ),

                "sender_name":
                    sender["name"],

                "sender_email":
                    sender["email"],

                "to":
                    msg.get(
                        "To",
                        ""
                    ),

                "date":
                    msg.get(
                        "Date",
                        ""
                    ),

                "body":
                    self.get_body(msg),

                "attachments":
                    []
            }

            if download_attachment:

                for part in msg.walk():

                    filename = (
                        part.get_filename()
                    )

                    if filename:

                        save_path = (
                            self.save_attachment(
                                part
                            )
                        )

                        if save_path:

                            mail_info[
                                "attachments"
                            ].append(
                                {
                                    "name":
                                        self.decode_mime_str(
                                            filename
                                        ),
                                    "path":
                                        save_path
                                }
                            )

            results.append(
                mail_info
            )

        return results

    # ==================================================
    # 搜索邮件
    # ==================================================
    def search_mail(
        self,
        keyword
    ):

        self._ensure_imap_connected()

        self.imap.select(
            "INBOX"
        )

        status, data = self.imap.search(
            None,
            f'TEXT "{keyword}"'
        )

        return [
            uid.decode()
            for uid in data[0].split()
        ]

    # ==================================================
    # 标记已读
    # ==================================================
    def mark_as_read(
        self,
        uid
    ):

        self._ensure_imap_connected()

        self.imap.store(
            uid,
            "+FLAGS",
            "\\Seen"
        )

    # ==================================================
    # 删除邮件
    # ==================================================
    def delete_mail(
        self,
        uid
    ):

        self._ensure_imap_connected()

        self.imap.store(
            uid,
            "+FLAGS",
            "\\Deleted"
        )

        self.imap.expunge()

    # ==================================================
    # 移动邮件
    # ==================================================
    def move_mail(
        self,
        uid,
        target_folder
    ):

        self._ensure_imap_connected()

        self.imap.copy(
            uid,
            target_folder
        )

        self.delete_mail(uid)

    # ==================================================
    # 发送纯文本邮件
    # ==================================================
    def send_mail(
        self,
        to_email,
        subject,
        content
    ):

        self._ensure_smtp_connected()

        msg = MIMEText(
            content,
            "plain",
            "utf-8"
        )

        msg["From"] = self.email_addr
        msg["To"] = to_email
        msg["Subject"] = subject

        self.smtp.sendmail(
            self.email_addr,
            [to_email],
            msg.as_string()
        )

        return True

    # ==================================================
    # 发送HTML邮件
    # ==================================================
    def send_html_mail(
        self,
        to_email,
        subject,
        html
    ):

        self._ensure_smtp_connected()

        msg = MIMEText(
            html,
            "html",
            "utf-8"
        )

        msg["From"] = self.email_addr
        msg["To"] = to_email
        msg["Subject"] = subject

        self.smtp.sendmail(
            self.email_addr,
            [to_email],
            msg.as_string()
        )

        return True

    # ==================================================
    # 发送附件邮件
    # ==================================================
    def send_mail_with_attachment(
        self,
        to_email,
        subject,
        content,
        files
    ):

        self._ensure_smtp_connected()

        msg = MIMEMultipart()

        msg["From"] = self.email_addr
        msg["To"] = to_email
        msg["Subject"] = subject

        msg.attach(
            MIMEText(
                content,
                "plain",
                "utf-8"
            )
        )

        for file_path in files:

            filename = os.path.basename(
                file_path
            )

            with open(
                file_path,
                "rb"
            ) as f:

                part = MIMEApplication(
                    f.read()
                )

            part.add_header(
                "Content-Disposition",
                "attachment",
                filename=Header(
                    filename,
                    "utf-8"
                ).encode()
            )

            msg.attach(
                part
            )

        self.smtp.sendmail(
            self.email_addr,
            [to_email],
            msg.as_string()
        )

        return True
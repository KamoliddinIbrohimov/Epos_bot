import collections
import logging

logging.basicConfig(format=u'%(filename)s [LINE:%(lineno)d] #%(levelname)-8s [%(asctime)s]  %(message)s',
                    level=logging.INFO,
                    # level=logging.DEBUG,  # Can be replaced with a different logging level.
                    )

# Oxirgi log qatorlari xotirada — admin /log buyrug'i serverga kirmasdan ko'rsatadi.
RECENT_LOGS = collections.deque(maxlen=500)


class _RecentLogHandler(logging.Handler):
    def emit(self, record):
        # aiogram'ning har bir update haqidagi INFO yozuvlari buferni to'ldirib yubormasin.
        if record.name.startswith("aiogram") and record.levelno < logging.WARNING:
            return
        try:
            line = (f"{self.formatter.formatTime(record, '%m-%d %H:%M:%S')} "
                    f"{record.levelname} {record.filename}:{record.lineno}  {record.getMessage()}")
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                line += f" | {type(exc).__name__}: {exc}"
            RECENT_LOGS.append(line)
        except Exception:
            pass


_recent_handler = _RecentLogHandler()
_recent_handler.setFormatter(logging.Formatter())
logging.getLogger().addHandler(_recent_handler)

import logging
import os
import json
from logging.handlers import RotatingFileHandler
from app.config import config

# Ensure logs directory exists
os.makedirs("logs", exist_ok=True)

class ModuleFilter(logging.Filter):
    def filter(self, record):
        if not hasattr(record, "module_name"):
            # If logger is sub-logger assistant.XYZ, extract XYZ
            if record.name.startswith("assistant."):
                record.module_name = record.name.split(".", 1)[1]
            else:
                record.module_name = record.name
        return True

class CustomFormatter(logging.Formatter):
    def format(self, record):
        timestamp = self.formatTime(record, self.datefmt)
        level = record.levelname
        msg = record.getMessage()
        
        # Collect extra arguments
        meta = {}
        # We can extract anything in record.__dict__ that is not standard
        standard_attrs = {
            'args', 'asctime', 'created', 'exc_info', 'exc_text', 'filename', 
            'funcName', 'levelname', 'levelno', 'lineno', 'module', 'module_name',
            'msecs', 'msg', 'name', 'pathname', 'process', 'processName', 
            'relativeCreated', 'stack_info', 'thread', 'threadName'
        }
        for k, v in record.__dict__.items():
            if k not in standard_attrs and not k.startswith('_'):
                meta[k] = v
                
        # Inject module name if available
        module_str = f" [{record.module_name}]" if hasattr(record, "module_name") else ""
        
        log_line = f"{timestamp} [{level}]{module_str}: {msg}"
        if record.exc_info:
            log_line += f"\n{self.formatException(record.exc_info)}"
        if meta:
            try:
                log_line += f" {json.dumps(meta)}"
            except Exception:
                log_line += f" {meta}"
            
        return log_line

def setup_logger():
    level_map = {
        "debug": logging.DEBUG,
        "info": logging.INFO,
        "warn": logging.WARNING,
        "error": logging.ERROR
    }
    log_level = level_map.get(config.app.log_level.lower(), logging.INFO)

    root_logger = logging.getLogger("assistant")
    root_logger.setLevel(log_level)
    root_logger.propagate = False
    
    # Reset existing handlers
    root_logger.handlers = []

    # Console Handler
    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_formatter = CustomFormatter(datefmt="%Y-%m-%d %H:%M:%S")
    console_handler.setFormatter(console_formatter)
    console_handler.addFilter(ModuleFilter())
    root_logger.addHandler(console_handler)

    # File Handlers
    try:
        error_handler = RotatingFileHandler("logs/error.log", maxBytes=10*1024*1024, backupCount=3, encoding="utf-8")
        error_handler.setLevel(logging.ERROR)
        error_handler.setFormatter(console_formatter)
        error_handler.addFilter(ModuleFilter())
        root_logger.addHandler(error_handler)

        combined_handler = RotatingFileHandler("logs/combined.log", maxBytes=10*1024*1024, backupCount=3, encoding="utf-8")
        combined_handler.setLevel(log_level)
        combined_handler.setFormatter(console_formatter)
        combined_handler.addFilter(ModuleFilter())
        root_logger.addHandler(combined_handler)
    except Exception as e:
        print(f"Warning: Could not configure file loggers: {e}")

    return root_logger

# Initialize logger
logger = setup_logger()

def create_module_logger(module_name: str) -> logging.LoggerAdapter:
    sub_logger = logging.getLogger(f"assistant.{module_name}")
    # In case the child loggers are not automatically configured with root level
    sub_logger.setLevel(logger.level)
    return logging.LoggerAdapter(sub_logger, {"module_name": module_name})

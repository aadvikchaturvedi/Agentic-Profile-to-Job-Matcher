import sys
from loguru import logger


def setup_logging() -> None:
    logger.remove()

    logger.add(
        sys.stdout,
        format=(
            "<green>{time:HH:mm:ss}</green> | "
            "<level>{level: <7}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan> | "
            "<level>{message}</level>"
        ),
        level="INFO",
        colorize=True,
        diagnose=False,  # tracebacks must not include local values (resume text)
    )

    logger.add(
        "logs/agentic-matcher.log",
        rotation="1 day",
        retention="6 days",  # /privacy promises 7 days in total
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <7} | {name}:{function} | {message}",
        level="DEBUG",
        diagnose=False,
    )

    logger.info("Logging configured")

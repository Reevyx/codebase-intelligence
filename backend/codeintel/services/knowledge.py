"""Catálogos usados para interpretar dependencias externas. Clasificar por catálogo es inferencia, no observación."""

from __future__ import annotations

CATEGORIES: dict[str, set[str]] = {
    "persistencia": {
        "sqlite3",
        "sqlalchemy",
        "sqlmodel",
        "psycopg",
        "psycopg2",
        "psycopg2-binary",
        "asyncpg",
        "pymongo",
        "motor",
        "peewee",
        "tortoise-orm",
        "aiosqlite",
        "pymysql",
        "mongoose",
        "@prisma/client",
        "pg",
        "mysql2",
        "mysql",
        "better-sqlite3",
        "knex",
        "sequelize",
        "typeorm",
        "drizzle-orm",
        "mongodb",
        "sqlite",
        "localStorage",
        "sessionStorage",
        "indexedDB",
        "alembic",
        "dexie",
    },
    "red": {
        "requests",
        "httpx",
        "aiohttp",
        "urllib",
        "urllib3",
        "http",
        "socket",
        "axios",
        "node-fetch",
        "https",
        "got",
        "ky",
        "fetch",
        "WebSocket",
        "XMLHttpRequest",
        "EventSource",
        "net",
        "ws",
        "socket-io-client",
        "socket.io-client",
        "grpcio",
    },
    "archivos": {"io", "shutil", "tempfile", "fs", "fs-extra", "boto3", "@aws-sdk/client-s3", "zipfile", "tarfile"},
    "procesos": {"subprocess", "child_process", "execa", "multiprocessing"},
    "autenticación": {
        "pyjwt",
        "passlib",
        "bcrypt",
        "argon2-cffi",
        "authlib",
        "python-jose",
        "oauthlib",
        "jsonwebtoken",
        "bcryptjs",
        "passport",
        "next-auth",
        "@auth/core",
        "jose",
        "@clerk/nextjs",
        "itsdangerous",
        "flask-login",
    },
    "caché": {"redis", "aioredis", "cachetools", "pymemcache", "lru-cache", "ioredis", "node-cache", "diskcache"},
    "colas y tareas": {
        "celery",
        "rq",
        "dramatiq",
        "apscheduler",
        "pika",
        "aiokafka",
        "kafka-python",
        "bullmq",
        "bull",
        "amqplib",
        "kafkajs",
        "node-cron",
        "agenda",
        "threading",
    },
    "registro": {"logging", "loguru", "structlog", "winston", "pino", "sentry-sdk", "@sentry/node", "@sentry/react"},
    "IA": {"openai", "anthropic", "@anthropic-ai/sdk", "langchain", "transformers", "torch", "tensorflow", "ollama"},
    "servidor web": {
        "fastapi",
        "flask",
        "django",
        "starlette",
        "uvicorn",
        "express",
        "fastify",
        "hono",
        "koa",
        "next",
        "@nestjs/core",
        "sanic",
        "quart",
        "gunicorn",
    },
    "interfaz": {
        "react",
        "react-dom",
        "vue",
        "svelte",
        "@angular/core",
        "solid-js",
        "preact",
        "tkinter",
        "pyqt5",
        "pyqt6",
        "pyside6",
        "streamlit",
        "gradio",
        "textual",
    },
    "pruebas": {
        "pytest",
        "unittest",
        "vitest",
        "jest",
        "mocha",
        "@playwright/test",
        "playwright",
        "cypress",
        "hypothesis",
        "@testing-library/react",
        "supertest",
    },
}
CATEGORY_OF = {pkg: cat for cat, pkgs in CATEGORIES.items() for pkg in pkgs}
SINKS = ("persistencia", "red", "archivos", "procesos", "caché", "colas y tareas", "IA")


def ext_name(node_id: str) -> str:
    return node_id.split(":", 2)[2] if node_id.startswith("ext:") else ""


# Go y Java nombran los paquetes por ruta: vale el comienzo. `java.io` y `os` no están porque sirven para demasiadas cosas.
STARTS: dict[str, tuple[str, ...]] = {
    "persistencia": (
        "database/sql", "gorm.io", "github.com/jmoiron/sqlx", "github.com/jackc/pgx", "github.com/lib/pq", "github.com/mattn/go-sqlite3",
        "go.mongodb.org", "java.sql", "javax.sql", "javax.persistence", "jakarta.persistence", "org.hibernate", "org.springframework.data",
        "org.mybatis",
    ),
    "red": (
        "net/http", "net", "google.golang.org/grpc", "java.net", "org.apache.http", "com.squareup.okhttp", "okhttp3", "com.squareup.retrofit2",
        "io.grpc", "io.netty",
    ),
    "archivos": ("io/ioutil", "embed", "java.nio.file", "java.util.zip", "archive"),
    "procesos": ("os/exec",),
    "autenticación": ("github.com/golang-jwt", "golang.org/x/oauth2", "io.jsonwebtoken", "org.springframework.security"),
    "caché": ("github.com/redis", "github.com/go-redis", "redis.clients", "com.github.ben-manes.caffeine"),
    "colas y tareas": ("github.com/segmentio/kafka-go", "github.com/rabbitmq", "org.apache.kafka", "com.rabbitmq", "org.quartz-scheduler"),
    "registro": ("log", "go.uber.org/zap", "github.com/sirupsen/logrus", "github.com/rs/zerolog", "org.slf4j", "org.apache.logging", "java.util.logging"),
    "servidor web": (
        "github.com/gin-gonic/gin", "github.com/labstack/echo", "github.com/go-chi/chi", "github.com/gofiber/fiber", "github.com/gorilla/mux",
        "org.springframework.boot", "org.springframework.web", "javax.servlet", "jakarta.servlet",
    ),
    "": (  # guardan o interpretan datos, sin conectarse a nada
        "net/url", "net/mail", "net/netip", "net/textproto", "java.sql.Date", "java.sql.Time", "java.sql.Timestamp", "java.net.URI",
        "java.net.URISyntaxException", "java.net.URLEncoder", "java.net.URLDecoder", "java.net.MalformedURLException",
    ),
    "pruebas": ("testing", "net/http/httptest", "github.com/stretchr/testify", "junit", "org.junit", "org.mockito", "org.assertj", "org.hamcrest"),
}  # fmt: skip
START_OF = sorted(((start, cat) for cat, starts in STARTS.items() for start in starts), key=lambda x: -len(x[0]))
BY_PATH = {"gostd", "go", "jdk", "maven", "java"}


def category(node_id: str) -> str | None:
    name = ext_name(node_id)
    if name and node_id.split(":", 2)[1] in BY_PATH:
        return (
            next((cat for start, cat in START_OF if name == start or name.startswith((f"{start}/", f"{start}.", f"{start}:"))), None)
            or None
        )
    return CATEGORY_OF.get(name)


# Temas consultables: categoría de librería + raíces de identificadores que suelen nombrarlos
TOPICS: dict[str, tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]] = {
    # nombre: (palabras de la pregunta, raíces en símbolos, categorías)
    "autenticación y autorización": (
        ("autentic", "autoriz", "auth", "login", "sesion", "permiso", "session", "permission", "token"),
        ("auth", "login", "logout", "token", "jwt", "session", "permission", "role", "password", "credential", "guard"),
        ("autenticación",),
    ),
    "caché": (("cache", "caching", "memoiz"), ("cache", "memo", "ttl", "invalidate"), ("caché",)),
    "manejo de errores": (
        ("error", "excepc", "exception", "fallo"),
        ("error", "exception", "retry", "fallback", "boundary"),
        ("registro",),
    ),
    "persistencia": (
        ("persist", "base de datos", "database", "guarda", "almacen", "storage", "sql"),
        ("repository", "store", "database", "db", "save", "query", "migration", "schema", "session"),
        ("persistencia",),
    ),
    "tareas en segundo plano": (
        ("segundo plano", "background", "tarea", "worker", "job", "cola", "queue", "evento", "event"),
        ("worker", "job", "queue", "task", "schedule", "cron", "emit", "subscribe", "publish"),
        ("colas y tareas",),
    ),
    "registro de actividad": (("logging", "registro de", "logs", "telemetr"), ("log", "logger", "trace", "metric"), ("registro",)),
}

LAYERS: list[tuple[str, tuple[str, ...]]] = [
    ("Pruebas", ("test", "tests", "__tests__", "spec", "e2e", "fixtures")),
    (
        "Presentación",
        (
            "components",
            "component",
            "pages",
            "views",
            "ui",
            "screens",
            "widgets",
            "templates",
            "hooks",
            "styles",
            "layouts",
            "frontend",
            "client",
            "web",
        ),
    ),
    ("API", ("api", "routes", "routers", "controllers", "endpoints", "handlers", "graphql", "rest", "middleware")),
    (
        "Datos",
        (
            "models",
            "model",
            "db",
            "database",
            "repositories",
            "repository",
            "storage",
            "store",
            "stores",
            "migrations",
            "schema",
            "schemas",
            "entities",
            "dao",
            "prisma",
        ),
    ),
    ("Dominio y servicios", ("services", "service", "domain", "core", "usecases", "logic", "engine", "lib", "graph", "analyzers")),
    ("Infraestructura", ("config", "infra", "scripts", "deploy", "tools", "utils", "common", "shared", "helpers", "security")),
]

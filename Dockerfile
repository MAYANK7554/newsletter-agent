FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY newsletter_agent ./newsletter_agent
RUN pip install --no-cache-dir ".[openai,anthropic,xai,ollama]"
COPY data ./data
RUN useradd --create-home app && mkdir output && chown -R app output data
USER app
ENV HOST=0.0.0.0 PORT=8000
EXPOSE 8000
CMD ["newsletter-agent", "serve"]

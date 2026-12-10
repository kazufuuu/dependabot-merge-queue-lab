# 本番のイメージ。マルチステージビルド。Node でフロントエンド（web/）をビルドし、その結果を Python の最終ステージに入れる。
# バージョンは、どれもビルド引数で受け取る。Python は .python-version、Node は .node-version、
# uv は uv.lock から、api/build.sh が渡す。イメージの種類（slim など）は policy.json の image_variants。
# 引数を付け忘れると、FROM が成り立たずに失敗する。ビルドの context は、リポジトリの直下。
ARG PYTHON_TAG
ARG NODE_TAG
ARG UV_VERSION

FROM astral/uv:${UV_VERSION} AS uv

# フロントエンドを Node でビルドするステージ。npm のライブラリ（date-fns、zod など）は、このステージでだけ使う。
# 最終ステージに入れるのは、ビルドの結果（dist の静的なファイル）だけ。node_modules は入れない。
FROM node:${NODE_TAG} AS ui
WORKDIR /web
COPY web/package.json web/package-lock.json web/.npmrc ./
RUN npm ci
COPY web/tsconfig.json web/tsconfig.build.json ./
COPY web/src ./src
RUN npm run build

FROM python:${PYTHON_TAG} AS build
COPY --from=uv /uv /bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY api/pyproject.toml api/uv.lock ./
COPY api/src ./src
RUN uv sync --locked --no-dev

FROM python:${PYTHON_TAG} AS runtime
# root でないユーザーで動かす。UID は数値で指定し、Kubernetes の runAsNonRoot でも確かめられるようにする。
# /app の中身は root の所有のままにする。読むだけで書かないので、アプリから書き換えられないほうが安全。
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app /app
COPY --from=ui /web/dist /app/web
ENV PATH="/app/.venv/bin:$PATH"
USER 10001
CMD ["python", "-c", "import api"]

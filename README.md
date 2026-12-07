# Liveblog
[Download](https://github.com/liveblog/liveblog/archive/master.zip) •
[Fork](https://github.com/liveblog/liveblog) •
[License](https://github.com/liveblog/liveblog/blob/master/LICENSE) •
[Documentation](http://sourcefabric.booktype.pro/live-blog-30-for-journalists/what-is-live-blog/) •
*Version 3.91.1*

[![Liveblog CI](https://github.com/liveblog/liveblog/workflows/Liveblog%20CI/badge.svg)](https://github.com/liveblog/liveblog/actions)

[![Lint](https://github.com/liveblog/liveblog/actions/workflows/lint.yml/badge.svg)](https://github.com/liveblog/liveblog/actions/workflows/lint.yml)

## Liveblog Setup

### Liveblog local setup (recommended)

Here it is assumed you are running Ubuntu Linux 20.04.6 LTS

#### Install the dependencies (for Mac OS users [follow this](https://github.com/liveblog/liveblog/blob/master/README-macos.md))

- Install Docker and Docker-Compose:

    ```sh
    $ sudo apt update
    $ sudo apt install apt-transport-https ca-certificates curl software-properties-common
    $ curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo apt-key add -
    $ sudo add-apt-repository "deb [arch=amd64] https://download.docker.com/linux/ubuntu focal stable"
    $ sudo apt install docker-ce
    ```
    ```sh
    $ sudo curl -L "https://github.com/docker/compose/releases/download/1.29.2/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
    $ sudo chmod +x /usr/local/bin/docker-compose
    ```

- Install python3 and other required tools:

    ```sh
    $ sudo apt install \
    python3 python3-dev python3-pip python3-lxml \
    build-essential libffi-dev git \
    libtiff5-dev libjpeg8-dev zlib1g-dev \
    libfreetype6-dev liblcms2-dev libwebp-dev \
    curl libfontconfig libssl-dev libbz2-dev \
    libncurses5-dev libreadline-dev libsqlite3-dev
    ```

- Install pyenv for Python environment management since we make use of Python 3.8:

    ```sh
    $ curl https://pyenv.run | bash
    ```

- Install Python 3.8 using pyenv:

    ```sh
    $ pyenv install 3.8.20
    ```

- Install volta, which installs the Node.js version pinned in `client/package.json`:

    ```sh
    $ curl https://get.volta.sh | bash
    ```

#### Configure the server

- Run docker-compose to spin up image with elasticsearch, redis and mongodb:

    ```sh
    $ cd liveblog
    $ docker-compose -f docker/docker-compose-dev-services.yml up
    ```

- Create a virtual environment and install server dependencies:

    ```sh
    $ cd server
    $ pyenv virtualenv 3.8.20 env
    $ pyenv activate env
    $ pip install "pip==20.2.3"
    $ pip install -r requirements.txt
    ```

  The exact pip version matters: `requirements.txt` pins `Flask` and `elasticsearch` to versions that Eve and eve-elastic declare incompatible, and only pip's legacy resolver accepts that.

- Add the default data:

    ```sh
    $ python3 manage.py app:initialize_data;
    $ python3 manage.py tenants:create -u admin -p admin -e 'admin@example.com' -fn Admin -ln Admin --name Local ;
    $ python3 manage.py register_local_themes ;
    ```

- Start the server within the virtual environment:

    ```sh
    $ honcho -f ../docker/Procfile-dev start
    ```

#### Configure the client

- Install dependencies for the client

    ```sh
    $ cd client
    $ npm install
    ```

- Run the client dev server (it talks to `http://localhost:5000/api` and `ws://localhost:5100` by default; override with `SUPERDESK_URL` and `SUPERDESK_WS_URL`):

    ```sh
    $ npm start
    ```

You can now access your local setup at http://localhost:9000 (user: admin, password: admin)


##### In Live Blog version 3.4 we updated the Superdesk core libraries to a version higher than v1.8. If you plan to use Amazon S3 to store your assets, please check [this information](AMAZON-S3-PUBLISHED-URL.MD))


### Liveblog Setup using Docker (outdated)

- #### Install Docker

    ```sh
    $ sudo apt-get install docker.io
    ```

    and make sure you can run [docker without sudo](http://askubuntu.com/questions/477551/how-can-i-use-docker-without-sudo).

- #### Create python virtualenv

    ```sh
    $ sudo apt-get install python-virtualenv
    $ virtualenv env
    ```

- #### Install docker-compose

    ```sh
    $ . env/bin/activate
    $ pip install -r docker/requirements.txt
    ```

- #### Running Prebuilt Setup
    ```sh
    $ ./scripts/docker-local-demo.sh
    ```

- #### Running Development Setup
    ```sh
    $ cd docker
    # start the containers
    $ docker-compose -f docker-compose-dev.yml -p lbdemo up -d

    # continue below once mongodb, elasticsearch and redis are ready to accept connections

    # To initialise data
    $ docker-compose -p lbdemo -f ./docker-compose-dev.yml run superdesk ./scripts/fig_wrapper.sh bash -c "\
    python3 manage.py app:initialize_data ;\
    echo '+++ sample data was prepopulated' ;\
    python3 manage.py tenants:create -u admin -p admin -e 'admin@example.com' -fn Admin -ln Admin --name Local ;\
    echo '+++ new tenant and admin user have been created' ;\
    python3 manage.py register_local_themes ;\
    echo '+++ liveblog: local themes were registered';"
    ```
    You can access your local setup at http://localhost:9000 (user: admin, password: admin) once the server is ready

    If you encounter the following error on logging in to liveblog in the server logs
    ```
    elasticsearch.exceptions.NotFoundError: TransportError(404, 'IndexMissingException[[liveblog] missing]')
    ```
    Run the below commands:
    ```sh
    $ docker-compose -p lbdemo -f ./docker-compose-dev.yml run superdesk ./scripts/fig_wrapper.sh bash -c "\
    curl -X POST elastic:9200/liveblog
    python3 manage.py app:rebuild_elastic_index --index=liveblog"
    ```

### Testing

Run the behavior tests for the syndication feature

```
cd server
behave --format progress2 --logging-level ERROR features/syndication.feature
```

### Miscellaneous

**Run liveblog front end in production mode**

```shell
cd client
npm run build
```

The production bundle is written to `client/dist`; serve it with any static file server.

**Worker recycling**

Gunicorn and Celery replace their worker processes periodically as a safety net against memory growth. Set any of these to `0` to disable that limit.

- `WEB_MAX_REQUESTS` (default `1000`): requests a gunicorn worker serves before it is restarted.
- `WEB_MAX_REQUESTS_JITTER` (default `100`): random extra requests added per worker, so workers do not all restart at once.
- `CELERY_WORKER_MAX_TASKS_PER_CHILD` (default `1000`): tasks a Celery pool process runs before it is replaced.
- `CELERY_WORKER_MAX_MEMORY_PER_CHILD` (default `307200`, in KiB): peak resident memory after which a Celery pool process is replaced once its current task finishes.

**Self-service registration**

`REGISTRATION_ENABLED` (default `false`) controls whether anyone can sign up and get a new tenant. When it is off, `POST /api/register` answers 404, the login screen hides "Create an account" and `register.html` says registration is not available. Set `REGISTRATION_ENABLED=true` only on the multi-tenant SaaS instance; dedicated instances keep it off. CLI commands that create tenants, such as `app:prepopulate`, work either way. `scripts/dev/up.sh` and CI turn it on, so set it yourself when you start the server another way and need the register page or the e2e suite.

## Quick start with Claude Code (local dev)

If you use [Claude Code](https://claude.com/claude-code), this repo ships
scripts and a skill that set up and run a local dev stack for you — no need to
memorise the Docker / honcho / webpack commands. After a one-time "trust this
project" prompt, just run:

```
/liveblog-setup    # first time only: installs deps, starts services, inits the DB
/liveblog-up       # start the app  (then open http://localhost:9000, log in admin / admin)
/liveblog-down     # stop everything
```

You can also just tell Claude "set me up to run liveblog" or "start liveblog"
in plain English. The underlying scripts live in [`scripts/dev/`](scripts/dev/)
and can be run directly (`./scripts/dev/up.sh`) if you prefer not to use Claude
Code. Prerequisites: Docker, [pyenv](https://github.com/pyenv/pyenv) with a
`3.8` virtualenv named `liveblog`, and [Volta](https://volta.sh). The
scripts check for these and tell you exactly what to install if anything's
missing.

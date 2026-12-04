#!/bin/sh
SCRIPT_DIR=$(readlink -e $(dirname "$0"))
(test -d $SCRIPT_DIR/env || virtualenv -p python2 $SCRIPT_DIR/env ) &&
. $SCRIPT_DIR/env/bin/activate
set -ue
pip install -r $SCRIPT_DIR/../docker/requirements.txt
cd $SCRIPT_DIR/../docker


docker-compose -p lbdemo -f ./docker-compose-prebuilt.yml run superdesk ./scripts/fig_wrapper.sh bash -c "\
  python3 manage.py app:initialize_data ;\
  echo '+++ sample data was prepopulated' ;\
  python3 manage.py tenants:create -u admin -p admin -e 'admin@example.com' -fn Admin -ln Admin --name Local ;\
  echo '+++ new tenant and admin user have been created' ;\
  python3 manage.py register_local_themes ;\
  echo '+++ liveblog: local themes were registered';\
  python3 manage.py schema:migrate ;\
  echo '+++ liveblog: elasticsearch schema was run due to changes in the api'" 

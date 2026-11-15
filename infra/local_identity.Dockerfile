FROM quay.io/keycloak/keycloak@sha256:0f198be292568439d700cdbfb893e69a6009bb43a94a06a945b1d3d506c76b13
RUN /opt/keycloak/bin/kc.sh build --db=dev-file

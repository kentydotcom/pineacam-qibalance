FROM nginx:1.27-alpine
RUN rm -f /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/site.conf
COPY index.html /usr/share/nginx/html/index.html
COPY img/ /usr/share/nginx/html/img/
EXPOSE 8080

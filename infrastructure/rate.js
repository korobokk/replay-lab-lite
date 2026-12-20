// One nginx worker. The window slides on every HTTP request including WS upgrades.
function exceeded(r) {
    const key = r.remoteAddress;
    const now = Date.now();
    const cache = ngx.shared.clients;
    const hits = JSON.parse(cache.get(key) || "[]").filter(t => t > now - 60000);
    if (hits.length >= 10) return "1";
    hits.push(now);
    cache.set(key, JSON.stringify(hits));
    return "0";
}
function count(r) {
    ngx.shared.traffic.incr("requests", 1, 0);
    if (r.status === 429) ngx.shared.traffic.incr("limited", 1, 0);
    if (r.status === 415) ngx.shared.traffic.incr("type", 1, 0);
    if (r.status === 403 && !/^(GET|HEAD|POST)$/.test(r.method))
        ngx.shared.traffic.incr("method", 1, 0);
    if (r.status >= 400 && r.status < 500) ngx.shared.traffic.incr("4xx", 1, 0);
    if (r.status >= 500) ngx.shared.traffic.incr("5xx", 1, 0);
}
function metrics(r) {
    let m = "";
    ["requests", "limited", "type", "method", "4xx", "5xx"].forEach(function(key) {
        m += 'lab_edge_total{kind="' + key + '"} ' + (ngx.shared.traffic.get(key) || 0) + '\n';
    });
    r.headersOut["Content-Type"] = "text/plain; version=0.0.4";
    r.return(200, m);
}
export default {exceeded, count, metrics};

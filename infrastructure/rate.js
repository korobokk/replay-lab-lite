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
export default {exceeded};

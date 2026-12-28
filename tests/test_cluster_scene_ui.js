'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function fixture() {
    const requests = [];
    const warnings = [];
    let reloads = 0;
    let tick;
    const elements = new Map();
    function element(selector) {
        if (!elements.has(selector)) {
            const e = {
                value: selector === '.clusterRgbProfile' || selector === '#clusterRgbProfile' ? '0;static' :
                    selector === '#deviceId' ? 'fictional-cluster' : '50',
                label: 'static', disabled: false, length: 1, handlers: {},
                val(value) { if (arguments.length) { this.value = value; return this; } return this.value; },
                on(name, fn) { this.handlers[name] = fn; return this; },
                find(query) {
                    const options = ['0;static', '0;off', '0;keyboard-white'].map(value => ({value}));
                    if (query === 'option') return {filter(fn) {return options.filter((o,i) => fn.call(o,i,o));}};
                    return {length: options.some(o => query === 'option[value="' + o.value + '"]') ? 1 : 0};
                },
                prop(name, value) { if (name === 'disabled') this.disabled = value; return this; },
                text(value) { if (arguments.length) this.label = value; return this; },
                attr(name) { return name === 'min' ? '0' : '100'; },
                css() { return this; }
            };
            elements.set(selector, e);
        }
        return elements.get(selector);
    }
    const document = {};
    const window = {};
    function $(value) {
        if (value === document) return { ready(fn) { fn(); } };
        if (typeof value === 'string') return element(value);
        return value;
    }
    $.ajax = function (opts) { requests.push(opts); };
    const ctx = vm.createContext({document, window, $, console, location: {reload() { reloads++; }},
        toast: {warning(message) { warnings.push(message); }, success() {}},
        setInterval(fn) { tick = fn; }, get i18n() {return window.i18n;}});
    vm.runInContext(fs.readFileSync('static/js/cluster.js','utf8'), ctx);
    const select = element('.clusterRgbProfile');
    const table = element('#table tbody tr td:nth-child(3)');
    const polls = () => requests.filter(r => r.url.startsWith('/api/devices/'));
    const posts = () => requests.filter(r => r.url === '/api/color');
    const change = value => {select.val(value); select.handlers.change.call(select);};
    const complete = (r, response) => {r.success?.(response); r.complete?.();};
    const fail = r => {r.error?.(); r.complete?.();};
    const snapshot = profile => ({device:{DeviceProfile:{RGBProfile:profile}}});
    return {select,table,polls,posts,tick:()=>tick(),change,complete,fail,snapshot,warnings,reloads:()=>reloads};
}

test('scene polling never overlaps or lets an older request overwrite current state', () => {
    const f=fixture();
    f.tick(); f.tick();
    assert.equal(f.polls().length,1);
    f.complete(f.polls()[0],f.snapshot('keyboard-white'));
    assert.equal(f.select.val(),'0;keyboard-white');
    assert.equal(f.table.label,'keyboard-white');
    f.tick();
    assert.equal(f.polls().length,2);
});

test('a requested scene is not shown as applied and pre-write poll cannot overwrite it', () => {
    const f=fixture();
    f.tick(); const old=f.polls()[0];
    f.change('0;keyboard-white');
    assert.equal(f.select.val(),'0;static');
    assert.equal(f.select.disabled,true);
    f.complete(old,f.snapshot('off'));
    assert.equal(f.table.label,'static');
    assert.equal(f.select.val(),'0;static');
    f.tick(); assert.equal(f.polls().length,1);
    f.complete(f.posts()[0],{status:1});
    assert.equal(f.reloads(),1);
});

test('rejected or failed scene change restores confirmed selection, no implicit repeat', () => {
    for(const mode of ['rejected','transport']){
        const f=fixture();f.change('0;off');
        if(mode==='rejected') f.complete(f.posts()[0],{status:0,message:'Not accepted'});
        else f.fail(f.posts()[0]);
        assert.equal(f.select.val(),'0;static');
        assert.equal(f.table.label,'static');
        assert.equal(f.select.disabled,false);
        assert.equal(f.reloads(),0);
        assert.equal(f.posts().length,1);
        assert.equal(f.warnings.length,1);
        f.tick();const latest=f.polls().at(-1);f.complete(latest,f.snapshot('keyboard-white'));
        assert.equal(f.select.val(),'0;keyboard-white');
    }
});

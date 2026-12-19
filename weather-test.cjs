const assert=require('node:assert/strict');
require('./docs/airport-weather.js');
const now=Date.parse('2026-12-19T09:30:00Z');
const x=globalThis.flightboardWeather.normalize({latestWeather:{rows:[{wob:'METAR VHHH 190900Z 35017KT 9999 -RA FEW020 14/12 Q1020 NOSIG'}]},airportReports:{reports:[{type:'taf',origin:'TAF VHHH 190800Z 1909/2015 34015KT 9999 SCT020 TEMPO 1909/1915 4000 RA'}]}},now);
assert.equal(x.wind_direction,'350');assert.equal(x.temperature,14);assert.equal(x.precipitation.length,1);
console.log('Weather parser OK');

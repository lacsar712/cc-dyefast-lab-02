/* 色牢度染厂台 · cloths */
(function () {
  DF.bindPage({
    active: 'cloths',
    apiBase: '/api/cloths',
    preferredKeys: ['id', 'lot_no', 'fabric', 'gsm', 'status', 'note'],
    formMap: {
      gsm: (v) => Number(v),
    },
  });
})();

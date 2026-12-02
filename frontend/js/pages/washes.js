/* 色牢度染厂台 · washes */
(function () {
  DF.bindPage({
    active: 'washes',
    apiBase: '/api/washes',
    preferredKeys: ['id', 'test_no', 'lot_no', 'grade', 'status', 'note'],
    formMap: {
      grade: (v) => Number(v),
    },
  });
})();

/* 色牢度染厂台 · rubs */
(function () {
  DF.bindPage({
    active: 'rubs',
    apiBase: '/api/rubs',
    preferredKeys: ['id', 'test_no', 'lot_no', 'dry_grade', 'wet_grade', 'status', 'note'],
    formMap: {
      dry_grade: (v) => Number(v),
      wet_grade: (v) => Number(v),
    },
  });
})();

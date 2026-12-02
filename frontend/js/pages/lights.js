/* 色牢度染厂台 · lights */
(function () {
  DF.bindPage({
    active: 'lights',
    apiBase: '/api/lights',
    preferredKeys: ['id', 'test_no', 'lot_no', 'hours', 'grade', 'status', 'note'],
    formMap: {
      hours: (v) => Number(v),
      grade: (v) => Number(v),
    },
  });
})();

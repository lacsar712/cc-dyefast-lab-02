/* 色牢度染厂台 · grades */
(function () {
  DF.bindPage({
    active: 'grades',
    apiBase: '/api/grades',
    preferredKeys: ['id', 'grade_no', 'lot_no', 'de_cmc', 'rank', 'status', 'note'],
    formMap: {
      de_cmc: (v) => Number(v),
    },
  });
})();

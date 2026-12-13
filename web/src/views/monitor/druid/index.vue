<template>
   <div>
      <div>{{ $t('monitor.druid.placeholder') }}</div>
      <!-- <i-frame v-model:src="url"></i-frame> -->
   </div>
</template>

<script setup>
import iFrame from '@/components/iFrame'

import { ref } from 'vue';

const url = ref(window.BASE_API + '/druid/login.html');
</script>

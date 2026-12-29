<script setup lang="ts">
import { useId } from 'vue';
import type { Department } from '../../domain/landingData';
import IsoBlock from './IsoBlock.vue';
defineProps<{ kind: Department | 'store' }>();
const uid = useId();
</script>
<template>
  <g>
    <defs>
      <linearGradient :id="uid + 'glass'" x2="1" y2="1">
        <stop stop-color="#8cc8ff" stop-opacity=".76" /><stop
          offset=".7"
          stop-color="#d9f7ff"
          stop-opacity=".4"
        /><stop offset="1" stop-color="#62a9fa" stop-opacity=".8" />
      </linearGradient>
      <g :id="uid + 'person'">
        <ellipse rx="10" ry="5" fill="#3268b9" opacity=".16" />
        <path d="M-5 -12V-2M3 -12V0" stroke="#223f7c" stroke-width="4" stroke-linecap="round" />
        <g class="iso-staff">
          <path d="M-7 -11V-20Q-6 -29 2 -26Q7 -25 7 -17L6 -10Q0 -6 -7 -11" fill="currentColor" />
          <path
            d="M-3 -24Q-7 -18 -13 -20"
            stroke="currentColor"
            stroke-width="4"
            fill="none"
            stroke-linecap="round"
          />
          <circle cy="-31" r="6.8" fill="#ffdfbf" />
          <path d="M-7 -31Q-9 -39 1 -39Q11 -37 6 -27L2 -25L-2 -33Z" fill="#193566" />
          <path
            v-if="kind === 'service'"
            d="M-5 -36Q4 -41 3 -30L-5 -27"
            fill="none"
            stroke="#1c89ff"
            stroke-width="2"
          />
        </g>
      </g>
      <g :id="uid + 'desk'">
        <IsoBlock transform="translate(-13 3)" :w="5" :d="17" :h="17" />
        <IsoBlock transform="translate(14 18)" :w="5" :d="17" :h="17" />
        <IsoBlock transform="translate(-14 -3)" :w="37" :d="22" :h="5" />
        <path d="M-11 10v-7" stroke="#2e5dac" stroke-width="3" />
        <g transform="matrix(1 .577 0 1 -23 -18)">
          <rect width="25" height="17" rx="1.5" fill="#173c86" stroke="white" />
          <path d="M4 4h12M4 8h6M12 8h8M4 12h10" stroke="#43ebff" stroke-width="1.5" />
        </g>
        <path d="M-9 14l13 7 -4 2 -13 -7Z" fill="#98bae8" />
        <use :href="'#' + uid + 'person'" x="-19" y="44" />
        <path d="M-31 27q-4 -12 2 -10l12 6q2 2 0 13l-13 -6Z" fill="#3665bc" stroke="#264f95" />
      </g>
      <g :id="uid + 'crate'">
        <IsoBlock :w="13" :d="13" :h="16" top="#ffda95" left="#f7b563" right="#dd883b" />
        <path d="M-8 3l13 8v6" fill="none" stroke="#fff3ce" stroke-width="3" />
        <path d="M-10 12l6 3v5l-6 -3Z" fill="white" />
      </g>
    </defs>
    <IsoBlock
      class="iso-floor"
      transform="translate(0 -59)"
      :w="102"
      :d="102"
      :h="10"
      top="#f7fcff"
      left="#bddaff"
      right="#8cb5f6"
      stroke="#fff"
      stroke-width="1.3"
    />
    <path d="M-90 0L0 -52L90 0L0 52Z" fill="#e1efff" />
    <path
      v-for="i in [-1, 1]"
      :key="i"
      :transform="'scale(' + i + ' 1)'"
      d="M-90 0V-52L0 -104V-52Z"
      :fill="'url(#' + uid + 'glass)'"
      stroke="#8dbfff"
    />
    <g v-for="i in [-1, 1]" :key="'wall' + i" :transform="'scale(' + i + ' 1)'">
      <path
        d="M-90 0V-52L0 -104V-52M-60 -17V-69M-30 -34V-86"
        stroke="white"
        stroke-width="3"
        fill="none"
      />
      <path d="M-90 -51L0 -103M-90 0L0 -52" stroke="#639fec" stroke-width="2" />
      <path d="M-83 -48l9 -5 -7 47 -6 3Z" fill="#fff" opacity=".5" />
    </g>
    <g v-if="kind === 'warehouse'">
      <g v-for="i in [0, 1, 2]" :key="i" :transform="`translate(${15 + i * 22} ${-68 + i * 12.7})`">
        <IsoBlock :w="22" :d="18" :h="52" top="#548dff" left="#2a5ab6" right="#2952ac" />
        <g v-for="n in [0, 1]" :key="n" :transform="'translate(-5 ' + (n * 23 + 4) + ')'">
          <use :href="'#' + uid + 'crate'" />
          <IsoBlock transform="translate(4 18)" :w="22" :d="19" :h="3" />
        </g>
      </g>
      <IsoBlock
        transform="translate(-47 -31)"
        :w="90"
        :d="23"
        :h="13"
        top="#548cce"
        left="#dae9ff"
      />
      <path
        v-for="i in 14"
        :key="i"
        :d="`M${-47 + i * 6} ${-31 + i * 3.46}l-23 13`"
        stroke="#b6d4ec"
        stroke-width="4"
      />
      <use :href="'#' + uid + 'crate'" x="-47" y="-43" /><use
        :href="'#' + uid + 'crate'"
        x="-22"
        y="-29"
      />
      <path d="M24 15v-30l-26 15v28" fill="none" stroke="#0055ff" stroke-width="6" />
      <path d="M1 4l19 -11" stroke="#00d3ed" stroke-width="3" />
      <use :href="'#' + uid + 'person'" x="45" y="16" color="#0078fa" />
    </g>
    <g v-else-if="kind === 'people'">
      <g transform="matrix(1 -.577 0 1 -72 -52)">
        <rect width="62" height="39" rx="2" fill="white" stroke="#458cff" stroke-width="2" />
        <path d="M8 31V22M21 31V18M34 31V20M47 31V11" stroke="#00b8d9" stroke-width="7" />
        <path d="M5 17L20 10L33 14L54 4" stroke="#0055ff" stroke-width="2" fill="none" />
      </g>
      <use :href="'#' + uid + 'person'" y="-21" color="#2868ee" />
      <IsoBlock transform="translate(-28 -13)" :w="68" :d="19" :h="16" />
      <use
        v-for="i in 3"
        :key="i"
        :href="'#' + uid + 'person'"
        :x="-65 + i * 23"
        :y="-1 + i * 13"
        :color="i === 2 ? '#0055ff' : '#00adca'"
      />
    </g>
    <g v-else>
      <g transform="matrix(1 .577 0 1 12 -86)">
        <rect
          width="62"
          height="35"
          rx="2"
          :fill="kind === 'research' ? '#183c7d' : '#0055ff'"
          stroke="white"
          stroke-width="2"
        />
        <path
          v-if="kind === 'research'"
          d="M22 10l-9 8 9 7M39 10l9 8 -9 7M34 6l-6 22"
          stroke="#57eaff"
          stroke-width="3"
          fill="none"
        />
        <path
          v-else-if="kind === 'service'"
          d="M18 20a13 13 0 1 1 26 0M19 17v9M43 17v9L32 28"
          stroke="white"
          stroke-width="4"
          fill="none"
        />
        <path v-else d="M18 11h26v6H18zm3 9h20v9H21Z" fill="white" />
      </g>
      <template v-if="kind === 'store'">
        <use :href="'#' + uid + 'person'" x="12" y="-17" color="#0055ff" />
        <IsoBlock transform="translate(-31 -43)" :w="85" :d="26" :h="30" left="#0064f5" />
        <path d="M-45 -9l56 33" stroke="#64e9ff" stroke-width="4" />
        <IsoBlock transform="translate(-18 -42)" :w="21" :d="11" :h="13" top="#204d96" />
        <use :href="'#' + uid + 'person'" x="-31" y="24" color="#00a8c5" />
      </template>
      <template v-else>
        <use :href="'#' + uid + 'desk'" x="-25" y="-38" color="#008fce" />
        <use :href="'#' + uid + 'desk'" x="28" y="-8" color="#0055ff" />
        <use v-if="kind === 'service'" :href="'#' + uid + 'person'" x="50" y="2" color="#1a4288" />
      </template>
    </g>
    <g transform="translate(68 -6)">
      <ellipse cy="11" rx="10" ry="5" fill="#709ae0" opacity=".32" />
      <path d="M-8 0L-6 10Q0 15 6 10L8 0Z" fill="#fff" />
      <path d="M0 3Q-16 -5 -10 -15Q-2 -15 0 3Q1 -19 10 -21Q15 -7 0 3" fill="#00b8b3" />
      <path d="M0 3Q-11 -14 1 -24Q8 -13 0 3" fill="#008cae" />
    </g>
  </g>
</template>
